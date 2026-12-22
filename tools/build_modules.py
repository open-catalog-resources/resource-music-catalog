"""Generate versioned full packs and optional deltas from release-group snapshots."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import zipfile
from urllib.parse import quote
import shutil

GENRES = ("rock", "pop", "jazz", "classical", "electronic", "dance", "hip hop", "blues",
          "soul", "funk", "country", "folk", "latin", "reggae", "metal")
NAMES = {"hip hop": "Hip Hop", "other": "Other", **{item: item.title() for item in GENRES if item != "hip hop"}}
SOURCE = "https://musicbrainz.org/doc/MusicBrainz_Database"
LICENSE = "CC0 core; CC BY-NC-SA 3.0 supplementary data"

# Explicit family aliases match the catalogue search vocabulary. Every source tag is retained.
FAMILIES = {
    "jazz": ("bebop", "hard bop", "post-bop", "big band", "dixieland", "swing", "ragtime"),
    "rock": ("grunge", "britpop", "shoegaze", "madchester", "post-punk", "new wave", "rock and roll"),
    "pop": ("britpop", "k-pop", "j-pop", "teen pop"),
    "blues": ("boogie-woogie", "rhythm and blues"),
    "classical": ("baroque", "opera", "chamber music", "contemporary classical", "romantic"),
    "electronic": ("electronica", "techno", "house", "ambient", "trance", "drum and bass", "dubstep", "idm", "synth-pop", "breakbeat", "downtempo"),
    "country": ("bluegrass", "americana", "honky-tonk"),
    "folk": ("americana", "traditional music", "neofolk"),
    "funk": ("p-funk", "go-go"),
    "hip hop": ("rap", "trap", "grime", "boom bap"),
    "latin": ("salsa", "bossa nova", "samba", "mambo", "merengue", "reggaeton", "bachata", "cumbia", "tango"),
    "reggae": ("dub", "ska", "rocksteady", "dancehall", "lovers rock"),
    "soul": ("motown", "rhythm and blues", "southern soul"),
    "dance": ("disco", "house", "eurodance", "techno", "dancehall"),
    "metal": ("grindcore", "djent"),
}
FAMILY_PATTERNS = [(re.compile(r"(?<![a-z0-9])" + re.escape(genre) + r"(?![a-z0-9])"),
                    set(FAMILIES.get(genre, ()))) for genre in GENRES]


def modules(tags, legacy=False):
    labels = set(tags.lower().split("|")) - {""}
    if legacy:
        output = [index for index, tag in enumerate(GENRES) if tag in labels]
    else:
        output = [index for index, (pattern, aliases) in enumerate(FAMILY_PATTERNS)
                  if any(pattern.search(label.replace("-", " ")) or label in aliases for label in labels)]
    return output or [len(GENRES)]

def stage(db, table, filename, legacy=False):
    counts = Counter()
    db.execute(f"CREATE TABLE {table}(module INTEGER,id TEXT,row TEXT)")
    with gzip.open(filename, "rt", encoding="utf-8") as source, db:
        assert source.readline().startswith("# MusicBrainz pack-v1 ")
        batch = []
        for line in source:
            row = line.rstrip("\n")
            fields = row.split("\t")
            if len(fields) != 7:
                raise ValueError("Invalid snapshot row")
            membership = modules(fields[5], legacy)
            counts[sum(1 << index for index in membership)] += 1
            batch.extend((index, fields[0], row) for index in membership)
            if len(batch) >= 5000:
                db.executemany(f"INSERT INTO {table} VALUES(?,?,?)", batch)
                batch.clear()
        db.executemany(f"INSERT INTO {table} VALUES(?,?,?)", batch)
    db.execute(f"CREATE UNIQUE INDEX {table}_key ON {table}(module,id)")
    db.commit()
    return counts

def asset(db, index, filename, delta=False, redirects=None):
    if delta:
        insert = """SELECT 'P',n.row FROM current n LEFT JOIN previous p USING(module,id)
                    WHERE n.module=? AND (p.row IS NULL OR n.row<>p.row) ORDER BY n.id"""
        delete = """SELECT 'D',p.id FROM previous p LEFT JOIN current n USING(module,id)
                    WHERE p.module=? AND n.id IS NULL ORDER BY p.id"""
        queries = (insert, delete)
    else:
        queries = ("SELECT 'P',row FROM current WHERE module=? ORDER BY id",)
    count = 0
    with filename.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=5) as output:
        for query in queries:
            for op, row in db.execute(query, (index,)):
                target = (redirects or {}).get(row) if op == "D" else None
                if target and db.execute("SELECT 1 FROM current WHERE module=? AND id=?", (index, target)).fetchone():
                    op, row = "M", f"{row}\t{target}"
                count += 1
                output.write(f"{op}\t{row}\n".encode())
    return {"file": filename.name, "bytes": filename.stat().st_size,
            "sha256": sha256(filename), "operations": count}

def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def metadata(path):
    return {"file": path.name, "bytes": path.stat().st_size, "sha256": sha256(path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--published", required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--previous-version")
    parser.add_argument("--redirects", type=Path, help="Optional verified JSON object mapping old MBIDs to replacements")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--source-snapshot", required=True)
    parser.add_argument("--statistics", type=Path, required=True)
    parser.add_argument("--previous-legacy", action="store_true", help="Use the pre-family module classification for the previous snapshot")
    options = parser.parse_args()
    if not re.fullmatch(r"[0-9]{8}(?:-[0-9]{6})?", options.version):
        parser.error("Use a sortable revision such as 20261219-001001")
    if bool(options.previous) != bool(options.previous_version):
        parser.error("--previous and --previous-version must be supplied together")
    redirects = json.loads(options.redirects.read_text()) if options.redirects else {}
    if not isinstance(redirects, dict) or any(
        not all(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value)
                for value in (old, new)) or old == new for old, new in redirects.items()
    ):
        parser.error("Redirects must map distinct MusicBrainz IDs")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", options.repository):
        parser.error("Invalid repository")
    if options.previous_version and options.previous_version >= options.version:
        parser.error("New version must be newer than its base")
    options.output.mkdir(parents=True, exist_ok=True)
    release_base = f"https://github.com/{options.repository}/releases/download/catalogue-{options.version}/"
    def url(file):
        return release_base + quote(file)
    with tempfile.TemporaryDirectory() as temp:
        db = sqlite3.connect(Path(temp) / "build.db")
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA synchronous=OFF")
        db.execute("PRAGMA cache_size=-131072")
        masks = stage(db, "current", options.snapshot)
        if options.previous:
            stage(db, "previous", options.previous, options.previous_legacy)
        packs = []
        for index, genre in enumerate((*GENRES, "other")):
            count = db.execute("SELECT count(*) FROM current WHERE module=?", (index,)).fetchone()[0]
            key = genre.replace(" ", "-")
            full = asset(db, index, options.output / f"{key}-{options.version}.tsv.gz")
            deltas = []
            if options.previous:
                delta = asset(db, index, options.output / f"{key}-{options.version}-delta.tsv.gz", True, redirects)
                delta["from"] = options.previous_version
                deltas.append(delta)
            packs.append(dict(id=key, genre=NAMES[genre], bit=1 << index, version=options.version,
                              albums=count, installedBytes=count * 420, full=full, deltas=deltas))
        manifest = dict(format=1, minVersionCode=61, version=options.version, published=options.published,
                        source=SOURCE, license=LICENSE, bytesPerAlbum=420, packages=packs,
                        membership=[{"mask": mask, "albums": count} for mask,count in sorted(masks.items())])
        manifest["sourceSnapshot"] = options.source_snapshot
        manifest["statistics"] = json.loads(options.statistics.read_text())
        if manifest["statistics"]["included"] != sum(masks.values()):
            raise ValueError("Snapshot row count does not match the manifest")
        for pack in packs:
            for file in [pack["full"], *pack["deltas"]]:
                file["url"] = url(file["file"])
            # Standalone ZIPs contain a neutral manifest and the exact checksummed payloads.
            local = dict(manifest, packages=[pack],
                         membership=[{"mask": pack["bit"], "albums": pack["albums"]}])
            archive_path = options.output / f"{pack['id']}-{options.version}.zip"
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("catalogue.json", json.dumps(local))
                for file in [pack["full"], *pack["deltas"]]:
                    archive.write(options.output / file["file"], file["file"])
            pack["zip"] = dict(metadata(archive_path), url=url(archive_path.name))
        # The compact snapshot is retained with the release as the base for future deltas.
        retained = options.output / "snapshot.tsv.gz"
        shutil.copyfile(options.snapshot, retained)
        manifest["snapshot"] = dict(metadata(retained), url=url(retained.name))
        manifest_path = options.output / "catalogue.json"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        for path in options.output.iterdir():
            if path.is_file() and path.stat().st_size >= 2 * 1024**3:
                raise ValueError(f"Release asset exceeds 2 GiB: {path.name}")
        db.close()
        print(sum(masks.values()), "unique albums,", len(packs), "modules,", sum(p["albums"] for p in packs), "memberships")

if __name__ == "__main__":
    main()
