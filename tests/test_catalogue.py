import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REPO = 'open-catalog-resources/resource-music-catalog'


def group(number, title, genres, kind='Album'):
    return {'id': f'00000000-0000-4000-8000-{number:012d}', 'title': title,
            'artist-credit': [{'name': 'Test artist'}], 'first-release-date': '1960-01-01',
            'primary-type': kind, 'secondary-types': [], 'rating': {'votes-count': 2},
            'genres': [{'name': name, 'count': 2} for name in genres]}


def fixture(directory, version, groups, previous=None):
    directory.mkdir()
    source = directory / 'source.tar.xz'
    data = b''.join(json.dumps(item).encode() + b'\n' for item in groups)
    with tarfile.open(source, 'w:xz') as tar:
        entry = tarfile.TarInfo('mbdump/release-group')
        entry.size = len(data)
        tar.addfile(entry, io.BytesIO(data))
    snapshot, stats = directory / 'data.gz', directory / 'stats.json'
    out = directory / 'release'
    subprocess.run([sys.executable, ROOT / 'tools/extract_catalogue.py', source, snapshot,
                    '--snapshot', version, '--statistics', stats], check=True)
    cmd = [sys.executable, ROOT / 'tools/build_modules.py', snapshot, out, '--version', version,
           '--published', '2026-12-22', '--repository', REPO, '--source-snapshot', version, '--statistics', stats]
    if previous:
        cmd += ['--previous', previous, '--previous-version', '20261219-001001']
    subprocess.run(cmd, check=True)
    subprocess.run([sys.executable, ROOT / 'tools/verify_catalogue.py', out], check=True)
    return out, snapshot


class CatalogueTest(unittest.TestCase):
    def test_prebuilt_schema_and_legacy_revision(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as working:
            root=Path(working)
            release,_=fixture(root/'first','20261219-001001',[group(1,'Kind of Blue',['jazz','blues'])])
            subprocess.run([sys.executable, ROOT/'tools/sqlite_packs.py',release,'--release-version','20261222-000002'],check=True)
            subprocess.run([sys.executable, ROOT/'tools/verify_catalogue.py',release],check=True)
            manifest=json.loads((release/'catalogue.json').read_text())
            jazz=next(m for m in manifest['packages'] if m['id']=='jazz')
            self.assertEqual(jazz['version'],'20261219-001001')
            self.assertEqual(jazz['sqlite']['operations'],1)
            dbfile=root/'jazz.db'
            dbfile.write_bytes(gzip.decompress((release/jazz['sqlite']['file']).read_bytes()))
            with sqlite3.connect(dbfile) as db:
                self.assertEqual(db.execute("SELECT title FROM albums WHERE rowid IN (SELECT rowid FROM album_search WHERE album_search MATCH 'kind*')").fetchall(),[('Kind of Blue',)])
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(),('ok',))

    def test_complete_genres_and_incremental_updates(self):
        with tempfile.TemporaryDirectory() as working:
            root = Path(working)
            first, base = fixture(root / 'first', '20261219-001001', [
                group(1, 'First', ['hard bop', 'blues']), group(2, 'Deleted', ['rock']),
                group(3, 'Single', [], 'Single')])
            second, _ = fixture(root / 'second', '20261222-000001', [
                group(1, 'Edited', ['hard bop', 'blues']), group(3, 'Single', [], 'Single'),
                group(4, 'New', ['jazz'], 'EP')], base)
            manifest = json.loads((second / 'catalogue.json').read_text())
            self.assertEqual(manifest['statistics']['included'], 3)
            self.assertEqual(manifest['statistics']['type:Single'], 1)
            self.assertEqual(manifest['statistics']['type:EP'], 1)
            modules = {m['id']: m for m in manifest['packages']}
            self.assertEqual(modules['jazz']['albums'], 2)
            self.assertEqual(modules['blues']['albums'], 1)
            self.assertEqual(modules['other']['albums'], 1)
            self.assertEqual(modules['rock']['albums'], 0)
            with gzip.open(second / modules['rock']['deltas'][0]['file'], 'rt') as stream:
                self.assertEqual(stream.read(), 'D\t00000000-0000-4000-8000-000000000002\n')
            with zipfile.ZipFile(second / modules['jazz']['zip']['file']) as zip_file:
                self.assertIn('catalogue.json', zip_file.namelist())
            with (second / modules['jazz']['full']['file']).open('ab') as stream:
                stream.write(b'bad')
            failed = subprocess.run([sys.executable, ROOT / 'tools/verify_catalogue.py', second],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.assertNotEqual(failed.returncode, 0)


if __name__ == '__main__':
    unittest.main()
