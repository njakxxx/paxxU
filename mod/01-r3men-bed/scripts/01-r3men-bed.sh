#!/usr/bin/env bash
# Overlay-Skript für SnapmakerU1-Extended-Firmware (paxx12):
# spielt das R3men Graphite Heated Bed in ALLE Klipper-Konfigurationen der Firmware ein:
#   printer.cfg      (V1-Board)
#   printer_v2.cfg   (V2-Board, MCU gd32h757 – wird von /etc/init.d/S60klipper gewählt)
#   factory*.cfg     (Werksmodus, V1 und V2)
# Geänderte Stellen sind mit "# autom. Task R3men-Heatbed" markiert.
# Wird von scripts/create_firmware.sh aufgerufen:  ./<overlay>/scripts/01-r3men-bed.sh "$ROOTFS_DIR"
set -eo pipefail

if [[ -z "$CREATE_FIRMWARE" ]]; then
  echo "Error: This script should be run within the create_firmware.sh environment."
  exit 1
fi

ROOTFS="${1:-$ROOTFS_DIR}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$ROOTFS/home/lava/origin_printer_data/config"

# Pflichtdateien: fehlt eine, hat sich das Firmware-Layout geändert -> Build abbrechen
for f in printer.cfg printer_v2.cfg; do
  [[ -f "$DIR/$f" ]] || { echo "FEHLER: $DIR/$f nicht gefunden – Firmware-Layout hat sich geändert."; exit 1; }
done

shopt -s nullglob
CFGS=("$DIR"/printer*.cfg "$DIR"/factory*.cfg)
shopt -u nullglob

echo ">> R3men Graphite Bed -> ${#CFGS[@]} Dateien:"
printf '   %s\n' "${CFGS[@]##*/}"
python3 "$HERE/tools/apply_r3men_bed.py" --no-backup --strict "${CFGS[@]}"

# Gegenprobe: Build schlägt fehl, wenn in irgendeiner Datei etwas fehlt
python3 "$HERE/tools/apply_r3men_bed.py" --check "${CFGS[@]}"
echo ">> R3men Graphite Bed in allen Konfigurationen eingespielt."
