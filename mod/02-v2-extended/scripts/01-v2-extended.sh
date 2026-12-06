#!/usr/bin/env bash
# Overlay-Skript (paxxU): überträgt die paxx12-Extended-Anpassungen von printer.cfg
# auf printer_v2.cfg (V2-Board, MCU gd32h757). paxx12 patcht nur printer.cfg.
# Geänderte Stellen: "# autom. Task R3men-Heatbed (V2-Extended…".
# Wird von scripts/create_firmware.sh aufgerufen:  ./<overlay>/scripts/01-v2-extended.sh "$ROOTFS_DIR"
set -eo pipefail

if [[ -z "$CREATE_FIRMWARE" ]]; then
  echo "Error: This script should be run within the create_firmware.sh environment."
  exit 1
fi

ROOTFS="${1:-$ROOTFS_DIR}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
CFG="$ROOTFS/home/lava/origin_printer_data/config/printer_v2.cfg"
[[ -f "$CFG" ]] || { echo "FEHLER: $CFG nicht gefunden – Firmware-Layout hat sich geändert."; exit 1; }

python3 "$HERE/tools/port_extended_v2.py" --rootfs "$ROOTFS"
echo ">> paxx12-Extended-Anpassungen in printer_v2.cfg übertragen."
