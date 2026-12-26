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
rm -rf "$APP" "$APP.old"
[ $PURGE = 1 ] && rm -rf "$HOME/.config/archipel" "$HOME/.local/state/archipel" "$HOME/.cache/archipel"
echo "archipel is removed.$([ $PURGE = 1 ] || echo ' Your settings are still in ~/.config/archipel and ~/.local/state/archipel.')"
grep -qs 'archipel' "$NIRI/config.kdl" && echo "Some keys in ~/.config/niri/config.kdl still call archipel: remove or change those lines." || true
