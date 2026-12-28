# Read by the PKGBUILD of niri-git (prepare.sh adds the line that does it). Builds niri with same-frame glass (niri.patch) and
# windows that obey physics (physics.patch, on top of it) and glass that melts together (fuse.patch, on top of both) as far as they fit this version, and exactly as it is when they do
# not: an update of niri never fails because of them.

_glass_dir=$(dirname "${BASH_SOURCE[0]}")
_glass_say() { printf '==> archipel: %s\n' "$1"; mkdir -p "$_glass_state"; printf '%s\n' "$2" "$1" > "$_glass_state/last-build"; }
_glass_state=${XDG_STATE_HOME:-$HOME/.local/state}/archipel/niri-glass

if declare -f prepare build >/dev/null; then
    eval "_glass_was_$(declare -f prepare)"
    eval "_glass_was_$(declare -f build)"

    # Undo what is left of the last build first, or git cannot take in the new version.
    _glass_clean() { git reset -q --hard && git clean -fdq src resources niri-ipc niri-config; }

    # Put one patch in; if it was made for a slightly different version, git may move it.
    _glass_put() {
        if git apply --check "$_glass_dir/$1" 2>/dev/null; then git apply "$_glass_dir/$1"; return; fi
        local ok=1
        git add -A src resources niri-ipc niri-config   # --3way compares with the index
        git apply --3way --check "$_glass_dir/$1" 2>/dev/null && git apply --3way "$_glass_dir/$1" && ok=0
        git reset -q
        return $ok
    }

    # Plain niri with the glass and nothing else.
    _glass_only() {
        _glass_clean
        if _glass_put niri.patch; then _glass_say "building niri with same-frame glass${1:-}" patched
        else _glass_clean; _glass_say "the glass patch does not fit this version: building plain niri" plain; return 1; fi
    }

    prepare() {
        ( cd "$srcdir/niri" && _glass_clean ) || return 1
        _glass_was_prepare || return 1
        cd "$srcdir/niri" || return 1
        rm -f "$srcdir/physics-in"
        _glass_only || return 0
        if [ -f "$_glass_dir/physics.patch" ]; then
            if _glass_put physics.patch; then _glass_say "building niri with same-frame glass and physics" patched; touch "$srcdir/physics-in"
            else _glass_only " (the physics patch does not fit this version)" || return 0; fi
        fi
        if [ -f "$_glass_dir/fuse.patch" ]; then
            if _glass_put fuse.patch; then touch "$srcdir/physics-in"       # what has to go again if it does not build
            else _glass_say "building niri with glass that does not melt (the patch for that does not fit this version)" patched; fi
        fi
        if [ -f "$_glass_dir/minimize.patch" ]; then
            if _glass_put minimize.patch; then _glass_say "building niri with same-frame glass, physics and native minimize" patched; touch "$srcdir/physics-in"
            else _glass_say "building niri without native minimize (minimize.patch does not fit this version)" patched; fi
        fi
        return 0
    }

    # The result counts, not only the exit status: the program has to be there and to start.
    _glass_try() {
        rm -f "$srcdir/niri/target/release/niri"
        ( cd "$srcdir" && _glass_was_build ) && "$srcdir/niri/target/release/niri" --version >/dev/null
    }

    build() {
        if _glass_try; then return 0; fi
        cd "$srcdir/niri" || return 1
        git diff --quiet && return 1                    # plain niri does not build either: not our doing
        if [ -f "$srcdir/physics-in" ]; then
            rm -f "$srcdir/physics-in"
            _glass_only " (it did not build with the patches on top)" && _glass_try && return 0
            cd "$srcdir/niri" || return 1
        fi
        _glass_clean
        _glass_say "niri did not build with the glass patch: building plain niri" plain
        _glass_try
    }
fi
