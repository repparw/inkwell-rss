#!/usr/bin/env bash
# Build the app against unmodified Inkwell headers at the catalog revision tested.
set -euo pipefail
cd "$(dirname "$0")"
upstream=$(cd "${1:?Pass the path to an Inkwell checkout}" && pwd)
test "$(git -C "$upstream" rev-parse HEAD)" = 0fb1ce6ad42fd748804c5a8f808b708805bb24b7
test "$(zig version)" = 0.16.0
mkdir -p build
zig cc -target arm-linux-musleabihf -mcpu=cortex_a9 -static -Os -s \
  -I"$upstream/third_party/stb" -I"$upstream/src/ui" reader.c -o build/rss -lm
cp rss.py miniflux.py pictures.py LICENSE build/
(cd build && sha256sum rss rss.py miniflux.py pictures.py LICENSE)
