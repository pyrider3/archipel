#!/bin/bash
# Run by desk settings through pkexec (the system asks for your password). Only fixed actions are accepted:
#   charge <BATn> <start%> <end%>   battery charge thresholds, kept across reboots by a udev rule
#   lid <battery-action> <ac-action> what closing the lid does (logind drop-in)
#   pam-fprint <sudo|polkit|both> <on|off>   toggle pam_fprintd.so safely in /etc/pam.d/sudo and/or /etc/pam.d/polkit-1
set -eu

apply_pam_fprint() {
  local dst="$1" vendor="$2" mode="$3" timeout="$4"
  local src=""
  if [[ -f "$dst" ]]; then
    src="$dst"
  elif [[ -n "$vendor" && -f "$vendor" ]]; then
    src="$vendor"
  else
    exit 4
  fi

  local tmp
  tmp=$(mktemp /etc/pam.d/.archipel-pam.XXXXXX)
  trap 'rm -f "$tmp"' RETURN

  if [[ "$mode" == "on" ]]; then
    [[ -r /usr/lib/security/pam_fprintd.so ]] || exit 3
    if grep -Eq '^[[:space:]]*auth[[:space:]]+[^[:space:]]+[[:space:]]+pam_fprintd\.so\b' "$src"; then
      if [[ "$dst" == "$src" ]]; then
        rm -f "$tmp"
        return 0
      fi
      cp "$src" "$tmp"
    else
      awk -v rule="auth       sufficient   pam_fprintd.so max-tries=3 timeout=${timeout}  # archipel-fprint" '
        !done && /^[[:space:]]*auth[[:space:]]/ { print rule; done=1 }
        { print }
      ' "$src" > "$tmp"
    fi
    grep -Eq '^[[:space:]]*auth[[:space:]]+[^[:space:]]+[[:space:]]+pam_fprintd\.so\b' "$tmp" || exit 5
    grep -Ev 'pam_fprintd\.so' "$tmp" | grep -Eq '^[[:space:]]*auth[[:space:]]' || exit 5
    chmod 0644 "$tmp"
    chown root:root "$tmp"
    mv -f "$tmp" "$dst"
  else
    [[ -f "$dst" ]] || { rm -f "$tmp"; return 0; }
    awk '!/^[[:space:]]*auth[[:space:]]+[^[:space:]]+[[:space:]]+pam_fprintd\.so([[:space:]]|$)/' "$dst" > "$tmp"
    grep -Eq '^[[:space:]]*auth[[:space:]]' "$tmp" || exit 5
    if [[ -n "$vendor" && -f "$vendor" ]] && cmp -s "$tmp" "$vendor"; then
      rm -f "$tmp" "$dst"
    else
      chmod 0644 "$tmp"
      chown root:root "$tmp"
      mv -f "$tmp" "$dst"
    fi
  fi
}

case "${1:-}" in
  charge)
    bat="$2"; start="$3"; end="$4"
    [[ "$bat" =~ ^BAT[0-9]$ && "$start" =~ ^[0-9]{1,3}$ && "$end" =~ ^[0-9]{1,3}$ ]] || exit 2
    (( end >= 50 && end <= 100 && start >= 0 && start < end )) || exit 2
    d=/sys/class/power_supply/$bat
    # raise end first when moving up, lower start first when moving down, so start < end always holds
    if (( end >= $(cat $d/charge_control_end_threshold) )); then
      echo "$end" > $d/charge_control_end_threshold; echo "$start" > $d/charge_control_start_threshold
    else
      echo "$start" > $d/charge_control_start_threshold; echo "$end" > $d/charge_control_end_threshold
    fi
    printf 'SUBSYSTEM=="power_supply", KERNEL=="%s", ATTR{charge_control_start_threshold}="%s", ATTR{charge_control_end_threshold}="%s"\n' \
      "$bat" "$start" "$end" > /etc/udev/rules.d/90-desk-charge-limit.rules
    ;;
  lid)
    ok='^(suspend|hibernate|poweroff|lock|ignore)$'
    [[ "$2" =~ $ok && "$3" =~ $ok ]] || exit 2
    mkdir -p /etc/systemd/logind.conf.d
    printf '[Login]\nHandleLidSwitch=%s\nHandleLidSwitchExternalPower=%s\n' "$2" "$3" > /etc/systemd/logind.conf.d/90-desk-lid.conf
    systemctl kill -s HUP systemd-logind
    ;;
  pam-fprint)
    target="${2:-}"; mode="${3:-}"
    [[ "$target" =~ ^(sudo|polkit|both)$ && "$mode" =~ ^(on|off)$ ]] || exit 2
    if [[ "$target" == "sudo" || "$target" == "both" ]]; then
      apply_pam_fprint /etc/pam.d/sudo "" "$mode" 15
    fi
    if [[ "$target" == "polkit" || "$target" == "both" ]]; then
      apply_pam_fprint /etc/pam.d/polkit-1 /usr/lib/pam.d/polkit-1 "$mode" 20
    fi
    ;;
  *) exit 2 ;;
esac
