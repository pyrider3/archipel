#!/bin/bash
# Run by desk settings through pkexec (the system asks for your password). Only two fixed actions are accepted.
#   charge <BATn> <start%> <end%>   battery charge thresholds, kept across reboots by a udev rule
#   lid <battery-action> <ac-action> what closing the lid does (logind drop-in)
set -eu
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
  *) exit 2 ;;
esac
