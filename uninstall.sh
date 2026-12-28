#!/usr/bin/env bash
# Remove archipel.   ./uninstall.sh           programs, services and commands; your settings and data stay
#                    ./uninstall.sh --purge   settings and data too (asks first)
set -euo pipefail
APP="$HOME/.local/share/archipel"; NIRI="$HOME/.config/niri"; UNITS="$HOME/.config/systemd/user"
PURGE=0
case "${1:-}" in '') ;; --purge) PURGE=1;; *) sed -n '2,3p' "$0"; exit 2;; esac
if [ $PURGE = 1 ]; then
  echo "This also deletes: ~/.config/archipel  ~/.local/state/archipel  ~/.cache/archipel"
  read -r -p "Type yes to go on: " a; [ "$a" = yes ] || exit 1
fi
[ -x "$APP/bin/archipel" ] && { "$APP/bin/archipel" glass off >/dev/null; "$APP/bin/archipel" off; } || true
rm -f "$UNITS"/archipel.service "$UNITS"/archipel-watchdog.service "$UNITS"/archipel-agenda-alarm.service "$UNITS"/archipel-agenda-sync.service "$UNITS"/archipel-agenda-sync.timer
systemctl --user daemon-reload 2>/dev/null || true
for f in archipel archipel-lock archipel-brightness archipel-screenshot; do
  [ "$(readlink "$HOME/.local/bin/$f" || true)" = "$APP/bin/$f" ] && rm -f "$HOME/.local/bin/$f"; done
rm -f "$HOME/.local/share/applications/archipel-settings.desktop"
if grep -qsF 'include optional=true "archipel.kdl"' "$NIRI/config.kdl"; then
  cp "$NIRI/config.kdl" "$NIRI/config.kdl.with-archipel"
  sed -i '/^\/\/ archipel: bar, islands and wallpaper$/d; /^include optional=true "archipel.kdl"$/d' "$NIRI/config.kdl"
fi
rm -f "$NIRI/archipel.kdl" "$NIRI/archipel-hide.kdl" "$NIRI/archipel-shot.kdl"
UMB="$HOME/.config/umbriel"
if grep -qs '"archipel.toml"' "$UMB/config.toml"; then
  cp "$UMB/config.toml" "$UMB/config.toml.with-archipel"; python3 "$APP/settings-app/umb.py" leave || true
fi
rm -f "$UMB"/archipel.toml "$UMB"/archipel-look.toml "$UMB"/archipel-shot.toml
HYPR="$HOME/.config/hypr"
if grep -qs 'archipel' "$HYPR/hyprland.lua" 2>/dev/null || grep -qs 'archipel.conf' "$HYPR/hyprland.conf" 2>/dev/null; then
  [ -f "$HYPR/hyprland.lua" ] && cp "$HYPR/hyprland.lua" "$HYPR/hyprland.lua.with-archipel"
  [ -f "$HYPR/hyprland.conf" ] && cp "$HYPR/hyprland.conf" "$HYPR/hyprland.conf.with-archipel"
  python3 "$APP/settings-app/hypr.py" leave || true
fi
rm -f "$HYPR"/archipel.lua "$HYPR"/archipel-look.lua "$HYPR"/archipel-shot.lua "$HYPR"/archipel-float.lua "$HYPR"/archipel-switch.lua "$HYPR"/archipel.conf "$HYPR"/archipel-look.conf
rm -rf "$APP" "$APP.old"
[ $PURGE = 1 ] && rm -rf "$HOME/.config/archipel" "$HOME/.local/state/archipel" "$HOME/.cache/archipel"
echo "archipel is removed.$([ $PURGE = 1 ] || echo ' Your settings are still in ~/.config/archipel and ~/.local/state/archipel.')"
grep -qs 'archipel' "$NIRI/config.kdl" && echo "Some keys in ~/.config/niri/config.kdl still call archipel: remove or change those lines." || true
grep -qs 'archipel' "$UMB/config.toml" 2>/dev/null && echo "Some keys in ~/.config/umbriel/config.toml still call archipel: remove or change those lines." || true
grep -qs 'archipel' "$HYPR/hyprland.lua" "$HYPR/hyprland.conf" 2>/dev/null && echo "Some keys in ~/.config/hypr still call archipel: remove or change those lines." || true
