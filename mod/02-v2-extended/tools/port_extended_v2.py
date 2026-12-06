#!/usr/bin/env python3
"""Überträgt die paxx12-Extended-Anpassungen von printer.cfg auf printer_v2.cfg.

Hintergrund: paxx12 patcht nur printer.cfg (V1-Board). Auf V2-Boards (MCU gd32h757)
lädt /etc/init.d/S60klipper aber printer_v2.cfg. Dort fehlen dann
  1. [include extended/klipper/*.cfg]  -> Extended-Klipper-Funktionen fehlen
  2. die Umstellung des Purifiers auf [fan_generic exhaust_fan]/[fan_generic circulation_fan].
     Das von paxx12 gepatchte klippy/extras/purifier.py verlangt aber exhaust_fan_name /
     inner_fan_name -> Klipper startet mit der unveränderten printer_v2.cfg nicht.

Es wird nur übertragen, was paxx12 an printer.cfg bzw. purifier.py tatsächlich gemacht hat
(abgelesen aus dem Rootfs). Pins bleiben die des V2-Boards.
Geänderte Stellen beginnen mit "# autom. Task R3men-Heatbed (V2-Extended…".

Aufruf:  python3 port_extended_v2.py --rootfs ROOTFS [--check]
"""
import argparse
import os
import re
import sys

MARK = "# autom. Task R3men-Heatbed (V2-Extended"
INCLUDE = "[include extended/klipper/*.cfg]"
SAVE_CONFIG = "#*# <---------------------- SAVE_CONFIG ---------------------->"
SECTION_RE = re.compile(r"^\[([^\]]+)\]")
KEY_RE = re.compile(r"^([A-Za-z0-9_]+)\s*[:=]\s*(.*?)\s*$")
# purifier-Option (ohne Präfix) -> fan_generic-Option
FAN_KEYS = {
    "pin": "pin", "max_power": "max_power", "cycle_time": "cycle_time",
    "hardware_pwm": "hardware_pwm", "kick_start_time": "kick_start_time",
    "off_below": "off_below", "shutdown_speed": "shutdown_speed",
    "tach_pin": "tachometer_pin", "tach_ppr": "tachometer_ppr",
    "tach_poll_interval": "tachometer_poll_interval",
}
FANS = (("exhaust", "exhaust_fan", "exhaust_fan_name"), ("inner", "circulation_fan", "inner_fan_name"))


def read(p):
    with open(p, encoding="utf-8") as f:
        lines = f.read().splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return lines


def section(lines, name):
    start = None
    for i, l in enumerate(lines):
        m = SECTION_RE.match(l)
        if start is None:
            if m and m.group(1).strip() == name:
                start = i
        elif m or l.startswith("#*#"):
            end = i
            while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
                end -= 1
            return start, end
    if start is None:
        return None
    end = len(lines)
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return start, end


def options(lines, sec):
    out = {}
    for l in lines[sec[0] + 1:sec[1]]:
        m = KEY_RE.match(l) if not l[:1].isspace() else None
        if m:
            out[m.group(1)] = m.group(2)
    return out


def wants(rootfs):
    """Was hat paxx12 in diesem Build an printer.cfg / purifier.py geändert?"""
    cfg = read(os.path.join(rootfs, "home/lava/origin_printer_data/config/printer.cfg"))
    pur = os.path.join(rootfs, "home/lava/klipper/klippy/extras/purifier.py")
    pur_txt = open(pur, encoding="utf-8").read() if os.path.exists(pur) else ""
    fan = section(cfg, "fan")
    fan_opts = options(cfg, fan) if fan else {}
    return {
        "include": any(l.strip() == INCLUDE for l in cfg),
        "fan_generic_purifier": "exhaust_fan_name" in pur_txt,
        "fan_exhaust": {k: fan_opts[k] for k in ("exhaust_fan", "exhaust_fan_id") if k in fan_opts},
    }


def port(lines, w, log):
    # 1) Purifier auf fan_generic umstellen
    if w["fan_generic_purifier"]:
        sec = section(lines, "purifier")
        if sec and "exhaust_fan_name" not in options(lines, sec):
            body = lines[sec[0] + 1:sec[1]]
            fans = {p: [] for p, _, _ in FANS}
            keep = []
            for l in body:
                m = KEY_RE.match(l) if not l[:1].isspace() else None
                hit = False
                if m:
                    for p, _, _ in FANS:
                        if m.group(1).startswith(p + "_"):
                            k = m.group(1)[len(p) + 1:]
                            if k not in FAN_KEYS:
                                raise SystemExit(f"FEHLER: unbekannte Purifier-Option {m.group(1)} – Umstellung nicht sicher.")
                            fans[p].append(f"{FAN_KEYS[k]}: {m.group(2)}\n")
                            hit = True
                if not hit and not re.match(r"^#\s*(exhaust|inner) fan\s*$", l.strip()):
                    keep.append(l)
            while keep and not keep[0].strip():
                keep.pop(0)
            new = []
            for p, name, _ in FANS:
                if not fans[p]:
                    raise SystemExit(f"FEHLER: keine {p}_*-Optionen in [purifier] gefunden.")
                new += [f"{MARK}: aus [purifier] {p}_* übernommen, Pins wie V2-Original)\n",
                        f"[fan_generic {name}]\n"] + fans[p] + ["\n"]
            new += [f"{MARK}: Lüfter jetzt über fan_generic, vorher exhaust_*/inner_* direkt hier)\n",
                    "[purifier]\n"]
            new += [f"{opt}: {name}\n" for _, name, opt in FANS]
            new += keep
            lines[sec[0]:sec[1]] = new
            log.append("  [purifier] -> [fan_generic exhaust_fan] + [fan_generic circulation_fan]")

    # 2) [fan] exhaust_fan / exhaust_fan_id wie in printer.cfg
    if w["fan_exhaust"]:
        sec = section(lines, "fan")
        if not sec:
            raise SystemExit("FEHLER: keine [fan]-Sektion in printer_v2.cfg.")
        have = options(lines, sec)
        add = [f"{k}: {v}\n" for k, v in w["fan_exhaust"].items() if k not in have]
        if add:
            lines[sec[1]:sec[1]] = [f"{MARK}: wie printer.cfg)\n"] + add
            log.append("  [fan] " + ", ".join(a.strip() for a in add))

    # 3) Extended-Includes
    if w["include"] and not any(l.strip() == INCLUDE for l in lines):
        idx = next((i for i, l in enumerate(lines) if l.rstrip() == SAVE_CONFIG), len(lines))
        block = ["#################################################################\n",
                 "###    extended custom includes\n",
                 "#################################################################\n",
                 f"{MARK}: fehlte in printer_v2.cfg)\n",
                 INCLUDE + "\n", "\n"]
        lines[idx:idx] = block
        log.append("  " + INCLUDE)


def check(lines, w):
    bad = []
    if w["include"] and not any(l.strip() == INCLUDE for l in lines):
        bad.append(INCLUDE + " fehlt")
    if w["fan_generic_purifier"]:
        sec = section(lines, "purifier")
        if sec:
            o = options(lines, sec)
            for _, name, opt in FANS:
                if o.get(opt) != name:
                    bad.append(f"[purifier] {opt} fehlt")
                if not section(lines, f"fan_generic {name}"):
                    bad.append(f"[fan_generic {name}] fehlt")
            old = [k for k in o if k.startswith(("exhaust_", "inner_")) and not k.endswith("_fan_name")]
            if old:
                bad.append("[purifier] noch alte Optionen: " + ", ".join(old))
    if w["fan_exhaust"]:
        sec = section(lines, "fan")
        o = options(lines, sec) if sec else {}
        bad += [f"[fan] {k} fehlt" for k in w["fan_exhaust"] if k not in o]
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rootfs", required=True)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    w = wants(a.rootfs)
    path = os.path.join(a.rootfs, "home/lava/origin_printer_data/config/printer_v2.cfg")
    lines = read(path)
    print(f">> paxx12-Änderungen an printer.cfg: include={w['include']}, "
          f"fan_generic-purifier={w['fan_generic_purifier']}, [fan]={w['fan_exhaust'] or '-'}")
    if not a.check:
        log = []
        port(lines, w, log)
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(lines)
        print(f"OK: {path}\n" + ("\n".join(log) if log else "  (nichts zu tun)"))
    bad = check(read(path), w)
    if bad:
        print("FEHLT in printer_v2.cfg:\n  " + "\n  ".join(bad))
        sys.exit(1)
    print("OK: printer_v2.cfg passt zu den paxx12-Änderungen")


if __name__ == "__main__":
    main()
