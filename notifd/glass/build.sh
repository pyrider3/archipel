#!/bin/sh
# Builds glass.so next to its source. Needs gcc.
set -e
cd "$(dirname "$0")"
gcc -O3 -march=native -fno-math-errno -fno-trapping-math -Wall -shared -fPIC -o glass.so.new glass.c -lm
mv glass.so.new glass.so
