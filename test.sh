#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
src=$PWD
upstream=$(cd "${1:?Pass the path to Inkwell}" && pwd)
python3 -m unittest
./build.sh "$upstream"
mkdir -p build/test
cd build/test
ln -sfn "$upstream/fonts" fonts
cp "$upstream"/src/ui/*.h .
sed -i 's|"/usr/share/fonts/inkwell/"|"fonts/"|' eink.h
python3 "$src/sampledata.py"
python3 "$src/rss_sample.py"
for test in test_screen test_rss_screen; do
  zig cc -target arm-linux-musleabihf -mcpu=cortex_a9 -static -Os -I"$upstream/third_party/stb" -I. "$src/$test.c" -o "$test" -lm
done
qemu-arm -cpu cortex-a9 ./test_screen > cloud.pgm
qemu-arm -cpu cortex-a9 ./test_rss_screen
