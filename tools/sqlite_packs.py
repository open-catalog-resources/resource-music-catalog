"""Generate immutable portable FTS4 SQLite packs from verified full TSV payloads."""
import argparse, gzip, hashlib, json, shutil, sqlite3, tempfile, time, zipfile
from pathlib import Path
from build_modules import metadata, sha256

SCHEMA = '''CREATE TABLE albums(rowid INTEGER PRIMARY KEY, mbid TEXT NOT NULL UNIQUE,
 title TEXT NOT NULL, artist TEXT NOT NULL, yr INTEGER, kind TEXT NOT NULL,
 genre TEXT NOT NULL, cover TEXT NOT NULL DEFAULT '', votes INTEGER NOT NULL DEFAULT 0);
CREATE TABLE genres(album INTEGER NOT NULL,tag TEXT NOT NULL,PRIMARY KEY(tag,album)) WITHOUT ROWID;
CREATE TABLE pack_meta(name TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE VIRTUAL TABLE album_search USING fts4(title,artist,tokenize=unicode61);
PRAGMA user_version=1;'''
INDEXES = '''CREATE INDEX album_year ON albums(yr,title COLLATE NOCASE,mbid);
CREATE INDEX album_votes ON albums(votes DESC,mbid);
CREATE INDEX album_title ON albums(title COLLATE NOCASE,mbid);
CREATE INDEX genre_album ON genres(album,tag);'''

def create_database(source, output, module):
    start=time.monotonic()
    db=sqlite3.connect(output)
    try:
        db.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=FILE; PRAGMA cache_size=-65536;'+SCHEMA)
        albums=[]; genres=[]; count=0
        with gzip.open(source,'rt',encoding='utf-8') as stream, db:
            for line in stream:
                op,ident,title,artist,year,kind,tags,votes=line.rstrip('\n').split('\t')
                assert op=='P'
                count+=1
                tags=list(dict.fromkeys(t.lower() for t in tags.split('|') if t))
                albums.append((count,ident,title,artist,int(year) if year.isdigit() else None,kind,tags[0] if tags else '',int(votes)))
                genres.extend((count,t) for t in tags)
                if len(albums)>=10000:
                    db.executemany('INSERT INTO albums(rowid,mbid,title,artist,yr,kind,genre,votes) VALUES(?,?,?,?,?,?,?,?)',albums)
                    db.executemany('INSERT INTO genres VALUES(?,?)',genres); albums.clear(); genres.clear()
            db.executemany('INSERT INTO albums(rowid,mbid,title,artist,yr,kind,genre,votes) VALUES(?,?,?,?,?,?,?,?)',albums)
            db.executemany('INSERT INTO genres VALUES(?,?)',genres)
        assert count==module['albums']
        db.executescript(INDEXES)
        with db:
            db.execute('INSERT INTO album_search(rowid,title,artist) SELECT rowid,title,artist FROM albums')
            db.execute("INSERT INTO album_search(album_search) VALUES('optimize')")
            db.executemany('INSERT INTO pack_meta VALUES(?,?)', [('module',module['id']),('version',module['version']),('albums',str(count)),('format','sqlite-fts4-v1')])
        db.execute('ANALYZE'); db.commit()
        assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
        assert db.execute('SELECT count(*) FROM album_search').fetchone()[0]==count
    finally: db.close()
    return time.monotonic()-start

def extend(directory, release_version=None, base=None):
    manifest_path=directory/'catalogue.json'; manifest=json.loads(manifest_path.read_text())
    old_version=manifest['version']; version=release_version or old_version
    if release_version:
        assert version>old_version
        manifest['version']=version
    root=manifest['snapshot']['url'].rsplit('/',1)[0].replace('catalogue-'+old_version,'catalogue-'+version)+'/'
    if release_version:
        manifest['snapshot']['url']=root+manifest['snapshot']['file']
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        work=Path(tmp)
        for module in manifest['packages']:
            if release_version:
                # Preserve the data revision. Older apps continue using the same TSV payloads.
                for p in [module['full'],*module['deltas']]: p['url']=root+p['file']
            db=work/'pack.db'; db.unlink(missing_ok=True)
            elapsed=create_database(directory/module['full']['file'],db,module)
            name=f"{module['id']}-{version}.sqlite.gz"; target=directory/name
            with db.open('rb') as src,target.open('wb') as raw,gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0,compresslevel=5) as stream: shutil.copyfileobj(src,stream,1024*1024)
            module['sqlite']={**metadata(target),'url':root+name,'operations':module['albums'],'format':'sqlite-fts4-v1','installedBytes':db.stat().st_size,'installedSha256':sha256(db)}
            module['installedBytes']=db.stat().st_size
            # Retain legacy standalone ZIPs as format-1 packages; online clients select SQLite.
            zip_path=directory/module['zip']['file']
            local=dict(manifest,packages=[{k:v for k,v in module.items() if k not in ('sqlite','zip')}],membership=[{'mask':module['bit'],'albums':module['albums']}])
            with zipfile.ZipFile(zip_path,'w',compression=zipfile.ZIP_STORED) as archive:
                archive.writestr('catalogue.json',json.dumps(local))
                for p in [module['full'],*module['deltas']]: archive.write(directory/p['file'],p['file'])
            module['zip']={**metadata(zip_path),'url':root+zip_path.name}
            print(json.dumps({'module':module['id'],'albums':module['albums'],'tsv_bytes':module['full']['bytes'],'sqlite_gzip_bytes':target.stat().st_size,'sqlite_bytes':db.stat().st_size,'build_seconds':round(elapsed,2)}),flush=True)
    manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);p.add_argument('--release-version');a=p.parse_args();extend(a.directory,a.release_version)
