#!/usr/bin/env bash
# Installs SleepGenerator on Raspberry Pi OS Lite (Bookworm, 64-bit) on a Pi 3 A+ or Pi Zero 2 W.
# Run from the repo:  sudo ./hardware/device/system/install.sh
# Sets up sleep sounds, Music Assistant (squeezelite), AirPlay 2 and Spotify Connect.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEVICE_DIR="$(dirname "$HERE")"
CONFIG_TXT=/boot/firmware/config.txt

echo "==> packages"
apt-get update
apt-get install -y ffmpeg python3-venv python3-numpy python3-scipy python3-yaml \
  python3-gpiozero python3-lgpio python3-spidev libportaudio2 alsa-utils squeezelite

echo "==> boot config (DigiAMP+, SPI for the LEDs)"
add_line() { grep -qxF "$1" "$CONFIG_TXT" || echo "$1" >> "$CONFIG_TXT"; }
sed -i 's/^dtparam=audio=on/dtparam=audio=off/' "$CONFIG_TXT"
add_line "dtoverlay=iqaudio-dacplus,unmute_amp"
add_line "dtparam=spi=on"
add_line "core_freq=250"   # stable SPI clock for the SK6812 LEDs

echo "==> user + app"
id sleepgen >/dev/null 2>&1 || useradd --system --groups audio,gpio,spi --home /opt/sleepgen sleepgen
mkdir -p /opt/sleepgen /etc/sleepgen
python3 -m venv --system-site-packages /opt/sleepgen/venv
/opt/sleepgen/venv/bin/pip install --upgrade "$DEVICE_DIR"
[ -f /etc/sleepgen/config.yaml ] || cp "$DEVICE_DIR/config.example.yaml" /etc/sleepgen/config.yaml

echo "==> audio mixing + music player"
cp "$HERE/asound.conf" /etc/asound.conf.direct
# Läuft der EQ (CamillaDSP) schon, hält er die DigiAMP+ allein. Dann muss "default" weiter in den Loopback
# zeigen, sonst bekommen AirPlay, Spotify und Music Assistant "Device or resource busy" und bleiben stumm.
if [ "${EQ:-0}" != "1" ] && systemctl is-enabled --quiet camilladsp 2>/dev/null; then
  echo "    EQ (CamillaDSP) ist aktiv: /etc/asound.conf bleibt auf der EQ-Variante"
  cp "$HERE/asound-eq.conf" /etc/asound.conf.eq
  cp "$HERE/asound-eq.conf" /etc/asound.conf
else
  cp "$HERE/asound.conf" /etc/asound.conf
fi
cat > /etc/default/squeezelite <<'SQ'
SL_NAME="Soundlampe"
SL_SOUNDCARD="default"
SB_EXTRA_ARGS="-a 160:4:: -C 5"
SQ

echo "==> services"
cp "$HERE/sleepgen.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable sleepgen squeezelite

# Optional EQ (CamillaDSP): sudo EQ=1 ./install.sh   (see hardware/docs/EQ.md; not tested on real hardware yet)
if [ "${EQ:-0}" = "1" ]; then
  echo "==> EQ (CamillaDSP)"
  CAMILLA_VERSION="${CAMILLA_VERSION:-v3.0.1}"
  echo snd-aloop > /etc/modules-load.d/snd-aloop.conf
  echo "options snd-aloop index=1" > /etc/modprobe.d/snd-aloop.conf
  modprobe snd-aloop index=1 || true
  if [ ! -x /usr/local/bin/camilladsp ]; then
    curl -fL "https://github.com/HEnquist/camilladsp/releases/download/${CAMILLA_VERSION}/camilladsp-linux-aarch64.tar.gz" \
      | tar -xz -C /usr/local/bin camilladsp
  fi
  mkdir -p /etc/camilladsp/profiles
  cp "$HERE"/camilladsp/*.yml /etc/camilladsp/profiles/
  for p in /etc/camilladsp/profiles/*.yml; do /usr/local/bin/camilladsp -c "$p"; done
  cp "$HERE/asound-eq.conf" /etc/asound.conf.eq
  cp "$HERE/camilladsp.service" /etc/systemd/system/
  install -m 755 "$HERE/sleepgen-eq" /usr/local/bin/sleepgen-eq
  systemctl daemon-reload
  /usr/local/bin/sleepgen-eq schlaf
fi

# AirPlay 2 and Spotify Connect (skip with AIRPLAY=0 / SPOTIFY=0)
"$HERE/streaming.sh"

echo
echo "Done. Edit /etc/sleepgen/config.yaml (MQTT host, user, password) and reboot."
