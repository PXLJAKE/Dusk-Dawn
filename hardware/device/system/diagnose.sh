#!/usr/bin/env bash
# Sammelt alles, was man braucht, um "AirPlay / Spotify / Klänge bleiben stumm" einzugrenzen.
# Im Moment des Fehlers ausführen, VOR einem Neustart:
#   sudo ./hardware/device/system/diagnose.sh
# Schreibt eine Textdatei nach /tmp und ändert nichts am System. Passwörter (config.yaml) werden nicht gelesen.
set -u
OUT="/tmp/soundlampe-diagnose-$(date +%Y%m%d-%H%M%S).txt"
SINCE="${SINCE:-3 days ago}"
SERVICES="sleepgen shairport-sync nqptp raspotify squeezelite camilladsp avahi-daemon"

sec() { printf '\n===== %s =====\n' "$*"; }
run() { printf '\n$ %s\n' "$*"; "$@" 2>&1 || echo "(Rückgabewert $?)"; }

{
  sec "System"
  run date
  run uptime
  run uname -a
  run cat /etc/os-release
  run free -m
  run df -h / /tmp
  command -v vcgencmd >/dev/null && run vcgencmd get_throttled
  command -v vcgencmd >/dev/null && run vcgencmd measure_temp

  sec "Dienste"
  for s in $SERVICES; do
    run systemctl is-active "$s"
    run systemctl show "$s" -p ActiveEnterTimestamp -p NRestarts -p MemoryCurrent -p Restart
  done
  run ps -eo pid,user,ni,pcpu,pmem,rss,etime,args --sort=-pcpu --cols 180

  sec "Versionen"
  run shairport-sync -V
  run nqptp -V
  run /opt/sleepgen/venv/bin/pip show sleepgen

  sec "Soundkarte und Mischer (dmix)"
  run aplay -l
  run cat /etc/asound.conf
  for f in /proc/asound/card*/pcm*p/sub*/status /proc/asound/card*/pcm*p/sub*/hw_params \
           /proc/asound/card*/pcm*p/sub*/sw_params /proc/asound/card*/pcm*p/sub*/info; do
    [ -r "$f" ] && run cat "$f"
  done
  run ipcs -m
  run ipcs -s
  run ls -l /dev/shm
  run amixer -c 0 sget Digital
  # Wer hält die Soundkarte offen?
  for p in /proc/[0-9]*; do
    if ls -l "$p/fd" 2>/dev/null | grep -q '/dev/snd/pcm'; then
      printf '%s %s: ' "${p#/proc/}" "$(cat "$p/comm" 2>/dev/null)"
      ls -l "$p/fd" 2>/dev/null | grep -o '/dev/snd/[^ ]*' | sort | uniq -c | tr '\n' ' '
      echo
    fi
  done

  sec "AirPlay-Konfiguration"
  run cat /etc/shairport-sync.conf
  run systemctl cat shairport-sync nqptp

  sec "Netzwerk"
  run ip -br addr
  run iw dev wlan0 get power_save
  run iw dev wlan0 link
  run ss -ulpn
  run ss -tlpn

  sec "Kernel-Meldungen (letzte 150 Zeilen)"
  run sh -c 'dmesg -T | tail -n 150'

  for s in $SERVICES; do
    sec "Log $s (seit $SINCE, höchstens 400 Zeilen)"
    run journalctl -u "$s" --since "$SINCE" --no-pager -n 400
  done
} > "$OUT" 2>&1

chmod 644 "$OUT"
echo "Fertig: $OUT"
echo "Auf den PC holen, zum Beispiel:  scp $(whoami 2>/dev/null || echo admin)@$(hostname -I 2>/dev/null | awk '{print $1}'):$OUT ."
