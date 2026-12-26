#!/bin/sh
# Builds livewin next to its source. Needs gcc, mesa, wayland and wayland-protocols.
set -e
cd "$(dirname "$0")"
P=$(pkg-config --variable=pkgdatadir wayland-protocols)/staging
T=$(mktemp -d); trap 'rm -r "$T"' EXIT
gen() { wayland-scanner client-header "$P/$1" "$T/$2.h"; wayland-scanner private-code "$P/$1" "$T/$2.c"; }
gen ../stable/linux-dmabuf/linux-dmabuf-v1.xml dmabuf
gen ext-image-copy-capture/ext-image-copy-capture-v1.xml copy
gen ext-image-capture-source/ext-image-capture-source-v1.xml source
gen ext-foreign-toplevel-list/ext-foreign-toplevel-list-v1.xml toplevel
gcc -O3 -march=native -Wall -I"$T" -o "${1:-livewin}" livewin.c "$T/copy.c" "$T/source.c" "$T/toplevel.c" "$T/dmabuf.c" $(pkg-config --cflags --libs wayland-client gbm egl glesv2)
