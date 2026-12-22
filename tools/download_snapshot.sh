#!/usr/bin/env bash
set -euo pipefail
snapshot=${1:?Specify the official snapshot identifier}
[[ "$snapshot" =~ ^[0-9]{8}-[0-9]{6}$ ]]
base="https://data.metabrainz.org/pub/musicbrainz/data/json-dumps/$snapshot"
mkdir -p input
curl --fail --silent --show-error --location --retry 3 "$base/SHA256SUMS" -o input/SHA256SUMS
curl --fail --silent --show-error --location --retry 3 "$base/release-group.tar.xz" -o input/release-group.tar.xz
(cd input && grep 'release-group.tar.xz$' SHA256SUMS | sha256sum --check -)
