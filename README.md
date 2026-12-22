# Music catalogue resources

Versioned, downloadable metadata derived from the official MusicBrainz release-group JSON snapshot. All release-group types are included. Records lacking a usable title or artist are counted explicitly. Genres are mapped using positive source tags and documented family aliases; groups without a matching family are stored in Other. Stable MusicBrainz IDs identify shared entries. No audio, artwork or private user data is distributed.

## Reproduction and updates

Run the `Catalogue generation` workflow manually in verify mode first. This builds synthetic fixtures, creates a temporary draft release using the built-in repository token, checks the release author and asset uploaders, and removes that draft. Publish mode verifies an official snapshot checksum, creates a full set of current genre packages, and computes matching deltas against the previous published compact snapshot when available. Choose an official JSON dump revision and a strictly newer catalogue version. The retained snapshot and manifest make future rebuilds reproducible. Release versions are immutable. If publishing fails after a draft has been created, inspect the draft privately and remove it before retrying the same version. Scheduled jobs are intentionally disabled so generation stays under manual control.

Each release includes a neutral `catalogue.json` manifest with exact asset sizes, SHA-256 digests, versioned HTTPS URLs, distinct group counts, membership counts, and per-genre ZIP files plus compressed TSV payloads. ZIPs contain a standalone neutral manifest and verified payloads. A delta requires its exact base revision. Missing deltas require a full refresh. The overall release budget is 7 GB and each asset must be less than 2 GiB.

## Licence and attribution

Source: MusicBrainz (https://musicbrainz.org/), official JSON data dumps (https://musicbrainz.org/doc/Development/JSON_Data_Dumps). Core metadata is CC0 1.0; supplementary genre, tag and rating information is treated as CC BY-NC-SA 3.0. See https://musicbrainz.org/doc/MusicBrainz_Database and https://creativecommons.org/licenses/by-nc-sa/3.0/. Dataset derivations are distributed under the applicable conditions. No retail sales statistics are inferred from vote counts. The release-group inventory does not include complete release-level tracks, credits or physical edition data; those require separate source datasets.

## Local verification

Python 3.11+ (standard library only): `python3 -m unittest discover -s tests -v`.
