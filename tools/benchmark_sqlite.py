"""Reproduce the first-install comparison (desktop machine, not Android)."""
import argparse,gzip,hashlib,sqlite3,tempfile,time,statistics,json
from pathlib import Path
from sqlite_packs import SCHEMA
def run(tsv, packed):
    with tempfile.TemporaryDirectory() as temp:
        old=Path(temp)/'legacy.db'; new=Path(temp)/'shard.db'
        start=time.perf_counter()
        db=sqlite3.connect(old)
        db.executescript(SCHEMA+'''CREATE INDEX album_year ON albums(yr,title,rowid);
CREATE INDEX album_votes ON albums(votes DESC,rowid);
CREATE INDEX album_title ON albums(title COLLATE NOCASE,rowid);
CREATE TABLE catalogue_members(module TEXT,mbid TEXT,PRIMARY KEY(module,mbid)) WITHOUT ROWID;
CREATE INDEX catalogue_members_album ON catalogue_members(mbid);
CREATE TABLE catalogue_managed(mbid TEXT PRIMARY KEY);
CREATE TABLE catalogue_revisions(mbid TEXT PRIMARY KEY,version TEXT NOT NULL);
PRAGMA journal_mode=WAL;''')
        count=0
        with db,gzip.open(tsv,'rt') as stream:
            for line in stream:
                _,mbid,title,artist,yr,kind,tagstr,votes=line.rstrip('\n').split('\t')
                tags=tagstr.split('|') if tagstr else []
                actual=db.execute('SELECT rowid FROM albums WHERE mbid=?',(mbid,)).fetchone()
                assert actual is None
                row=db.execute('INSERT INTO albums(mbid,title,artist,yr,kind,genre,votes) VALUES(?,?,?,?,?,?,?)',(mbid,title,artist, int(yr) if yr.isdigit() else None,kind,tags[0] if tags else '',int(votes))).lastrowid
                db.execute('INSERT INTO album_search(rowid,title,artist) VALUES(?,?,?)',(row,title,artist))
                for tag in tags: db.execute('INSERT OR IGNORE INTO genres VALUES(?,?)',(row,tag))
                db.execute('INSERT INTO catalogue_managed VALUES(?)',(mbid,))
                db.execute('INSERT OR REPLACE INTO catalogue_revisions VALUES(?,?)',(mbid,'20261222-000001'))
                db.execute('INSERT OR IGNORE INTO catalogue_members VALUES(?,?)',('jazz',mbid))
                count+=1
        db.close(); legacy_time=time.perf_counter()-start
        start=time.perf_counter()
        compressed_hash=hashlib.sha256()
        with packed.open('rb') as src:
            for data in iter(lambda:src.read(256*1024),b''): compressed_hash.update(data)
        h=hashlib.sha256()
        with gzip.open(packed,'rb') as src,new.open('wb') as out:
            for data in iter(lambda:src.read(256*1024),b''): h.update(data);out.write(data)
            out.flush(); import os;os.fsync(out.fileno())
        db=sqlite3.connect(new); assert db.execute('SELECT value FROM pack_meta WHERE name="albums"').fetchone()==(str(count),)
        db.execute("SELECT rowid FROM album_search WHERE album_search MATCH 'catalogue' LIMIT 1").fetchone()
        db.close(); install=time.perf_counter()-start
        def queries(path):
            con=sqlite3.connect(path)
            results={}
            for name,query,args in [('browse','SELECT mbid,title FROM albums ORDER BY votes DESC,mbid LIMIT 51',()),('artist', 'SELECT mbid,title FROM albums WHERE rowid IN (SELECT rowid FROM album_search WHERE album_search MATCH ?) ORDER BY votes DESC,mbid LIMIT 51',('artist:miles* artist:davis*',)),('all','SELECT mbid,title FROM albums WHERE rowid IN (SELECT rowid FROM album_search WHERE album_search MATCH ?) ORDER BY votes DESC,mbid LIMIT 51',('love*',))]:
                timings=[]
                for _ in range(20):
                    t=time.perf_counter(); rows=con.execute(query,args).fetchall();timings.append((time.perf_counter()-t)*1000)
                results[name]={'median_ms':round(statistics.median(timings),3),'p95_ms':round(sorted(timings)[18],3),'rows':len(rows)}
            con.close(); return results
        return {'albums':count,'legacy_seconds':round(legacy_time,3),'prebuilt_seconds':round(install,3),'legacy_download_bytes':tsv.stat().st_size,'prebuilt_download_bytes':packed.stat().st_size,'legacy_db_bytes':old.stat().st_size,'prebuilt_db_bytes':new.stat().st_size,'legacy_query':queries(old),'prebuilt_query':queries(new)}
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('tsv',type=Path);p.add_argument('sqlite',type=Path);a=p.parse_args();print(json.dumps(run(a.tsv,a.sqlite),indent=2))
