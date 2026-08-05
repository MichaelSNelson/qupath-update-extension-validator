#!/usr/bin/env bash
# Fetch QuPath library jars for a given version from the SciJava Maven repo
# (QuPath publishes there, NOT to Maven Central). Use the downloaded jars as the
# `old`/`new` `paths:` in a scout config -- no Gradle resolve needed.
#
# Usage:   scripts/fetch-qupath-jars.sh <version> [dest_dir] [extra_artifact ...]
# Example: scripts/fetch-qupath-jars.sh 0.8.0 ./qupath-jars/0.8.0
#
# Default artifacts are the three that carry the API surface extensions compile
# against: qupath-core, qupath-core-processing, qupath-gui-fx. Pass more as
# trailing args if a repo needs them (e.g. qupath-extension-bioformats).

set -euo pipefail

VERSION="${1:-}"
if [ -z "$VERSION" ]; then
  echo "usage: $0 <version> [dest_dir] [extra_artifact ...]" >&2
  exit 2
fi
DEST="${2:-./qupath-jars/$VERSION}"
shift || true
shift || true
ARTIFACTS=(qupath-core qupath-core-processing qupath-gui-fx "$@")

BASE="https://maven.scijava.org/content/repositories/releases/io/github/qupath"
mkdir -p "$DEST"

echo "Fetching QuPath $VERSION jars to $DEST"
ok=0
fail=0
for art in "${ARTIFACTS[@]}"; do
  url="$BASE/$art/$VERSION/$art-$VERSION.jar"
  out="$DEST/$art-$VERSION.jar"
  code=$(curl -sL -o "$out" -w "%{http_code}" "$url" || echo "000")
  if [ "$code" = "200" ] && [ -s "$out" ]; then
    echo "  [OK]   $art-$VERSION.jar"
    ok=$((ok + 1))
  else
    echo "  [FAIL] $art (HTTP $code) $url"
    rm -f "$out"
    fail=$((fail + 1))
  fi
done

echo "Done: $ok ok, $fail failed."
if [ "$ok" -eq 0 ]; then
  echo "Nothing fetched -- check the version string exists on SciJava releases." >&2
  exit 1
fi
echo "Point your scout config at:  paths: [ $DEST/*.jar ]"
