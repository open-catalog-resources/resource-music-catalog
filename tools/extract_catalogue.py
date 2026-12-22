"""Extract every release group from the official MusicBrainz JSON snapshot."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import tarfile
import re

MBID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


def clean(value):
    return " ".join((value or "").split()).replace("|", " ")


def extract(archive, output, revision):
    counts = Counter()
    with tarfile.open(archive, "r|xz") as dump, output.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=5) as target:
            target.write(f"# MusicBrainz pack-v1 {revision}\n".encode())
            for member in dump:
                if member.name != "mbdump/release-group":
                    continue
                for line in dump.extractfile(member):
                    group = json.loads(line)
                    counts["sourceRows"] += 1
                    identifier = group["id"]
                    if not MBID.fullmatch(identifier):
                        raise ValueError("Invalid release-group identifier")
                    artist = clean("".join((item.get("name") or item.get("artist", {}).get("name") or "") +
                                           (item.get("joinphrase") or "") for item in group.get("artist-credit", [])))
                    title = clean(group.get("title"))
                    if not artist or not title:
                        counts["missingTitleOrArtist"] += 1
                        continue
                    primary = clean(group.get("primary-type")) or "Unknown"
                    secondary = [clean(value) for value in group.get("secondary-types", [])]
                    genres = sorted((tag for tag in group.get("genres", []) if tag["count"] > 0),
                                    key=lambda tag: (-tag["count"], tag["name"]))
                    tags = list(dict.fromkeys(clean(tag["name"]).lower() for tag in genres if clean(tag["name"])))
                    year = (group.get("first-release-date") or "")[:4]
                    score = str((group.get("rating") or {}).get("votes-count", 0))
                    record_kind = ", ".join(dict.fromkeys([primary, *secondary]))
                    row = "\t".join([identifier, title, artist, year, record_kind, "|".join(tags), score])
                    if len(row) + 2 > 32768:
                        raise ValueError("Source row exceeds the supported importer length")
                    target.write((row + "\n").encode())
                    counts["included"] += 1
                    counts["type:" + primary] += 1
                break
            else:
                raise ValueError("Release-group member missing")
    if not counts["included"]:
        raise ValueError("Empty catalogue")
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--statistics", type=Path, required=True)
    args = parser.parse_args()
    counts = extract(args.archive, args.output, args.snapshot)
    args.statistics.write_text(json.dumps(counts, indent=2, sort_keys=True) + "\n")
    print(json.dumps(counts, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
