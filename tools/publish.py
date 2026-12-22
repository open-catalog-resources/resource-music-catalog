"""Publish verified catalogues only as the repository's GitHub Actions bot."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from verify_catalogue import verify

BOT = 'github-actions[bot]'


def gh(*args):
    return subprocess.check_output(['gh', *args], text=True)


def validate_identity():
    if os.environ.get('GITHUB_ACTIONS') != 'true' or not os.environ.get('GH_TOKEN'):
        raise RuntimeError('Publishing requires the workflow-scoped GITHUB_TOKEN')
    history = subprocess.check_output(['git', 'log', '--format=%an%x09%ae%x09%cn%x09%ce', 'HEAD'], text=True)
    for line in history.splitlines():
        author, email, committer, committer_email = line.split('\t')
        if any((name, address) not in {
            ('catalogue-automation', 'catalogue-automation@invalid.example'),
            (BOT, '41898282+github-actions[bot]@users.noreply.github.com'),
        } for name, address in [(author, email), (committer, committer_email)]):
            raise RuntimeError('Git history contains a non-neutral identity')


def release_data(repository, identifier):
    return json.loads(gh('api', f'repos/{repository}/releases/{identifier}'))


def publish(directory, probe=False):
    validate_identity()
    manifest = verify(directory)
    repository = os.environ['GITHUB_REPOSITORY']
    if repository != 'open-catalog-resources/resource-music-catalog':
        raise RuntimeError('Unexpected target repository')
    tag = ('verification-' + os.environ['GITHUB_RUN_ID'] if probe else 'catalogue-' + manifest['version'])
    existing = subprocess.run(['gh', 'release', 'view', tag, '--repo', repository],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if existing.returncode == 0:
        raise RuntimeError('Release already exists; revisions are immutable')
    notes = 'MusicBrainz metadata. Source and licence information are in catalogue.json. No audio or artwork is distributed.'
    result = json.loads(gh('api', '--method', 'POST', f'repos/{repository}/releases',
                           '-f', f'tag_name={tag}', '-f', f'target_commitish={os.environ["GITHUB_SHA"]}',
                           '-f', f'name={tag}', '-f', f'body={notes}', '-F', 'draft=true', '-F', 'prerelease=false'))
    identifier = result['id']
    try:
        if result['author']['login'] != BOT or not result['draft']:
            raise RuntimeError('Unexpected release author or state')
        files = sorted(directory.iterdir())
        gh('release', 'upload', tag, '--repo', repository, *[str(p) for p in files])
        # The release-assets endpoint paginates independently of the release object.
        assets = json.loads(gh('api', f'repos/{repository}/releases/{identifier}/assets?per_page=100'))
        if {a['name'] for a in assets} != {p.name for p in files}:
            raise RuntimeError('Unexpected asset list')
        for asset in assets:
            if asset['uploader']['login'] != BOT or asset['size'] != (directory / asset['name']).stat().st_size:
                raise RuntimeError('Unexpected asset identity or size')
            if asset.get('digest'):
                import hashlib
                with (directory / asset['name']).open('rb') as stream:
                    if asset['digest'] != 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest():
                        raise RuntimeError('Remote checksum mismatch')
        if probe:
            print('Draft release and all asset uploaders verified as GitHub Actions bot.')
            return
        gh('release', 'edit', tag, '--repo', repository, '--draft=false', '--latest')
        live = release_data(repository, identifier)
        if live['draft'] or live['author']['login'] != BOT:
            raise RuntimeError('Unexpected published release identity')
        print(f'Published {tag} as {BOT} with {len(assets)} verified assets.')
    finally:
        if probe:
            gh('api', '--method', 'DELETE', f'repos/{repository}/releases/{identifier}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--probe', action='store_true')
    args = parser.parse_args()
    publish(args.directory, args.probe)
