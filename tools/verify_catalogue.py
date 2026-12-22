"""Verify every release asset against the neutral manifest before publication."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import zipfile


def check_file(directory, metadata):
    name = metadata['file']
    if Path(name).name != name or name in ('', '.', '..'):
        raise ValueError('Unsafe asset name')
    path = directory / name
    if path.stat().st_size != metadata['bytes'] or path.stat().st_size >= 2 * 1024**3:
        raise ValueError(f'Invalid asset size: {name}')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != metadata['sha256']:
            raise ValueError(f'Invalid checksum: {name}')
    return path


def verify(directory):
    manifest = json.loads((directory / 'catalogue.json').read_text())
    files = {'catalogue.json'}
    counts = {}
    for module in manifest['packages']:
        payloads = [module['full'], *module['deltas']]
        for entry in payloads:
            path = check_file(directory, entry)
            with gzip.open(path, 'rb') as stream:
                count = sum(1 for line in stream if line)
            if count != entry['operations']:
                raise ValueError(f'Incomplete payload: {path.name}')
            files.add(path.name)
        if module['full']['operations'] != module['albums']:
            raise ValueError('Invalid module count')
        archive = check_file(directory, module['zip'])
        with zipfile.ZipFile(archive) as bundle:
            if set(bundle.namelist()) != {'catalogue.json', *(p['file'] for p in payloads)}:
                raise ValueError(f'Unexpected ZIP entries: {archive.name}')
            if bundle.testzip() is not None:
                raise ValueError(f'Invalid ZIP: {archive.name}')
            inner = json.loads(bundle.read('catalogue.json'))
            if inner['packages'][0]['id'] != module['id']:
                raise ValueError('Incorrect standalone ZIP manifest')
            for entry in payloads:
                with bundle.open(entry['file']) as stream:
                    if hashlib.file_digest(stream, 'sha256').hexdigest() != entry['sha256']:
                        raise ValueError('Incorrect ZIP payload')
        files.add(archive.name)
        counts[module['id']] = module['albums']
    snapshot = check_file(directory, manifest['snapshot'])
    with gzip.open(snapshot, 'rb') as stream:
        if not stream.readline().startswith(b'# MusicBrainz pack-v1 '):
            raise ValueError('Invalid snapshot header')
        total = sum(1 for line in stream if line)
    if total != sum(row['albums'] for row in manifest['membership']) or total != manifest['statistics']['included']:
        raise ValueError('Incorrect distinct-group count')
    files.add(snapshot.name)
    actual = {f.name for f in directory.iterdir() if f.is_file()}
    if files != actual:
        raise ValueError('Unexpected release asset(s)')
    size = sum((directory / name).stat().st_size for name in files)
    if size > 7_000_000_000:
        raise ValueError('Catalogue exceeds 7 GB release budget')
    print(json.dumps({'version': manifest['version'], 'groups': total, 'memberships': sum(counts.values()),
                      'assets': len(files), 'bytes': size, 'modules': counts}, sort_keys=True))
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    verify(parser.parse_args().directory)
