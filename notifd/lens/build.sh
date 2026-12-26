#!/bin/sh
# Builds lens.so next to its source. Needs gcc, wayland and gtk4.
set -e
cd "$(dirname "$0")"
T=$(mktemp -d); trap 'rm -r "$T"' EXIT
wayland-scanner client-header archipel-glass-v1.xml "$T/glass.h"; wayland-scanner private-code archipel-glass-v1.xml "$T/glass.c"
gcc -O2 -Wall -shared -fPIC -I"$T" -o lens.so lens.c "$T/glass.c" $(pkg-config --cflags --libs gtk4-wayland wayland-client) -lm
