#!/usr/bin/env bash
# Install archipel for the current user. Nothing is done as root, nothing outside your home is touched.
#   ./install.sh             copy the programs, build two small helpers, set up services, commands and the settings app
#   ./install.sh --niri      also add archipel's rules to ~/.config/niri/config.kdl (one include line; a backup is kept)
#   ./install.sh --umbriel   the same for the Umbriel compositor (~/.config/umbriel/config.toml)
#   ./install.sh --hyprland  the same for Hyprland (~/.config/hypr/hyprland.lua or hyprland.conf)
#   ./install.sh --import    also carry over settings from Noctalia or an earlier version
#   ./install.sh --start     also start it right away ("archipel on")
#   ./install.sh --check     only say what is missing on this computer
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/share/archipel"; HOUSE="$HOME/.config/archipel"; BIN="$HOME/.local/bin"
UNITS="$HOME/.config/systemd/user"; NIRI="$HOME/.config/niri"
UMB="$HOME/.config/umbriel"; HYPR="$HOME/.config/hypr"
CHECK=0; RULES=0; UMBRIEL=0; HYPRLAND=0; IMPORT=0; START=0
for a in "$@"; do case "$a" in
  --check) CHECK=1;; --niri) RULES=1;; --umbriel) UMBRIEL=1;; --hyprland) HYPRLAND=1;; --import) IMPORT=1;; --start) START=1;;
  -h|--help) sed -n '2,9p' "$0"; exit 0;; *) echo "unknown option: $a" >&2; exit 2;; esac; done
say() { printf '  %s\n' "$*"; }

# --- what this computer needs. Left: how to test for it; right: the Arch package
need=(); nice=()
have() { command -v "$1" >/dev/null 2>&1; }
pymod() { python3 -c "import $1" >/dev/null 2>&1; }
gir() { python3 -c "import gi; gi.require_version('$1', '$2')" >/dev/null 2>&1; }
have niri || have umbriel || have Hyprland || need+=(niri);  pymod gi || need+=(python-gobject);   pymod cairo || need+=(python-cairo)
pymod numpy || need+=(python-numpy);    pymod PIL || need+=(python-pillow);   pymod dbus || need+=(python-dbus)
gir Gtk 4.0 || need+=(gtk4);            gir Gtk4LayerShell 1.0 || need+=(gtk4-layer-shell); gir Rsvg 2.0 || need+=(librsvg)
have grim || need+=(grim);              have notify-send || need+=(libnotify); have wpctl || need+=(wireplumber)
have pactl || need+=(libpulse);         fc-list 2>/dev/null | grep 'Noto Sans CJK' >/dev/null || need+=(noto-fonts-cjk)
have slurp || nice+=(slurp);            have wl-copy || nice+=(wl-clipboard);  have cava || nice+=(cava)
have hyprlock || nice+=(hyprlock);      have swaylock || nice+=(swaylock);     have swayidle || nice+=(swayidle)
gir PolkitAgent 1.0 || nice+=(polkit);  have bluetoothctl || nice+=(bluez-utils); have nmcli || nice+=(networkmanager)
python3 -c "import gi; gi.require_version('Gst', '1.0'); from gi.repository import Gst; Gst.init(None); f = Gst.ElementFactory.find; assert f('pipewiresrc') and f('mp4mux') and (f('nvh264enc') or f('x264enc'))" >/dev/null 2>&1 || nice+=(gst-plugin-pipewire gst-plugins-good gst-plugins-bad gst-plugins-ugly)   # recording
have qalc || nice+=(libqalculate);     have playerctl || nice+=(playerctl);    have gcc || nice+=(gcc)
if [ ${#need[@]} -gt 0 ]; then echo "Missing: ${need[*]}"; echo "  sudo pacman -S --needed ${need[*]}"; fi
if [ ${#nice[@]} -gt 0 ]; then echo "Optional, some features need them: ${nice[*]}"; echo "  sudo pacman -S --needed ${nice[*]}"; fi
[ $CHECK = 1 ] && { [ ${#need[@]} -eq 0 ] && echo "Everything that is required is there."; exit 0; }
[ ${#need[@]} -eq 0 ] || exit 1

echo "Installing archipel"
if [ "$HERE" != "$APP" ]; then
  new="$APP.new"; rm -rf "$new"; mkdir -p "$new"
  (cd "$HERE" && tar --exclude=.git --exclude=__pycache__ -cf - .) | tar -C "$new" -xf -
  # put the new folder in place in one go; the previous one is kept once, as archipel.old
  if [ -e "$APP" ]; then rm -rf "$APP.old"; mv "$APP" "$APP.old"; fi
  mv "$new" "$APP"
  say "programs   $APP"
fi
for b in glass livewin lens; do
  sh "$APP/notifd/$b/build.sh" >/dev/null 2>&1 && say "built      notifd/$b" || say "not built  notifd/$b (the glass themes work without it, more slowly)"
done
python3 -m compileall -q "$APP" >/dev/null 2>&1 || true      # starts faster, and every island takes less memory
mkdir -p "$HOUSE" "$BIN" "$UNITS" "$HOME/.local/share/applications"
[ -e "$HOUSE/config.toml" ] || { cp "$APP/config.example.toml" "$HOUSE/config.toml"; say "settings   $HOUSE/config.toml"; }
if [ $IMPORT = 1 ]; then "$APP/bin/archipel-import"; fi
for f in archipel archipel-lock archipel-brightness archipel-screenshot; do ln -sfn "$APP/bin/$f" "$BIN/$f"; done
say "commands   archipel, archipel-lock, archipel-brightness, archipel-screenshot"
cp "$APP"/systemd/* "$UNITS/"; systemctl --user daemon-reload 2>/dev/null || true
say "services   archipel.service and helpers"
mkdir -p "$HOME/.local/share/icons/hicolor/scalable/apps"
[ -f "$APP/icons/archipel.svg" ] && cp "$APP/icons/archipel.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/archipel.svg"
cat > "$HOME/.local/share/applications/archipel.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Archipel
Comment=Floating-island Wayland desktop shell
Exec=$BIN/archipel settings
Icon=archipel
Terminal=false
Categories=Settings;DesktopSettings;
StartupNotify=false
DESK
cat > "$HOME/.local/share/applications/archipel-settings.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=桌面设置
Name[en]=Desktop Settings
Comment=archipel, niri and the system in one place
Exec=python3 $APP/settings-app/ds_app.py
Icon=preferences-system-symbolic
Terminal=false
Categories=Settings;
DESK
if [ $UMBRIEL = 1 ] && [ -f "$UMB/config.toml" ]; then
  cp "$APP/umbriel/archipel.toml" "$UMB/"; cp "$UMB/config.toml" "$UMB/config.toml.before-archipel"
  if python3 "$APP/settings-app/umb.py" join && umbriel config validate >/dev/null 2>&1; then say "umbriel    added the three files to [include.optional] (backup: config.toml.before-archipel)"
  else cp "$UMB/config.toml.before-archipel" "$UMB/config.toml"; rm -f "$UMB/archipel.toml"; say "umbriel    NOT changed: this Umbriel does not accept archipel.toml (it needs 1.1 or newer)"; fi
fi
if [ $HYPRLAND = 1 ] && { [ -f "$HYPR/hyprland.lua" ] || [ -f "$HYPR/hyprland.conf" ]; }; then
  mkdir -p "$HYPR"
  if [ -f "$HYPR/hyprland.lua" ]; then
    cp "$APP/hyprland/archipel.lua" "$HYPR/"; cp "$HYPR/hyprland.lua" "$HYPR/hyprland.lua.before-archipel"
    if python3 "$APP/settings-app/hypr.py" join; then say "hyprland   added archipel.lua to hyprland.lua (backup: hyprland.lua.before-archipel)"
    else cp "$HYPR/hyprland.lua.before-archipel" "$HYPR/hyprland.lua"; rm -f "$HYPR/archipel.lua"; say "hyprland   NOT changed: Hyprland rejected archipel.lua"; fi
  else
    cp "$APP/hyprland/archipel.conf" "$HYPR/"; cp "$HYPR/hyprland.conf" "$HYPR/hyprland.conf.before-archipel"
    if python3 "$APP/settings-app/hypr.py" join; then say "hyprland   added archipel.conf to hyprland.conf (backup: hyprland.conf.before-archipel)"
    else cp "$HYPR/hyprland.conf.before-archipel" "$HYPR/hyprland.conf"; rm -f "$HYPR/archipel.conf"; say "hyprland   NOT changed"; fi
  fi
fi
mkdir -p "$NIRI"; cp "$APP/niri/archipel.kdl" "$APP/niri/archipel-hide.kdl" "$NIRI/"
line='include optional=true "archipel.kdl"'
if [ $RULES = 1 ] && [ -f "$NIRI/config.kdl" ] && ! grep -qF "$line" "$NIRI/config.kdl"; then
  cp "$NIRI/config.kdl" "$NIRI/config.kdl.before-archipel"
  printf '\n// archipel: bar, islands and wallpaper\n%s\n' "$line" >> "$NIRI/config.kdl"
  if niri validate >/dev/null 2>&1; then say "niri       added the include line (backup: config.kdl.before-archipel)"
  else mv "$NIRI/config.kdl.before-archipel" "$NIRI/config.kdl"; rm -f "$NIRI/archipel.kdl" "$NIRI/archipel-hide.kdl"
    say "niri       NOT changed: this niri does not accept archipel.kdl (it needs 26.04 or newer)"; fi
fi
if ! grep -qsF "$line" "$NIRI/config.kdl"; then       # the rules file must not lie there unused: the islands would film themselves
  rm -f "$NIRI/archipel.kdl" "$NIRI/archipel-hide.kdl"; [ $UMBRIEL = 1 ] || [ $HYPRLAND = 1 ] || echo; [ $UMBRIEL = 1 ] || [ $HYPRLAND = 1 ] || echo "Not added to niri. To do it: $APP/install.sh --niri"; fi
if [ $START = 1 ]; then "$BIN/archipel" on; else echo; echo "Start it with:  archipel on"; fi
echo "Keys to copy into your config:  niri: $APP/niri/archipel-binds.kdl  |  Umbriel: $APP/umbriel/archipel-binds.toml  |  Hyprland: $APP/hyprland/archipel-binds.lua"
