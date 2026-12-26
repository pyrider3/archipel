#!/bin/sh
# paru runs this in the folder of every package that it is about to build (PreBuildCommand). Only niri-git concerns us.
[ "${PKGBASE:-$(basename "$PWD")}" = niri-git ] && [ -f PKGBUILD ] || exit 0
HOOK=$(dirname "$(readlink -f "$0")")/hook.sh
[ -f "$HOOK" ] || exit 0
grep -q '# archipel glass$' PKGBUILD || printf '\n[ -f "%s" ] && source "%s" # archipel glass\n' "$HOOK" "$HOOK" >> PKGBUILD
exit 0
