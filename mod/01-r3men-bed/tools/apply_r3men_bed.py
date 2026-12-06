#!/usr/bin/env python3
"""Spielt die R3men-Graphite-Bed-Konfiguration in Klipper-cfg-Dateien des Snapmaker U1 ein.

Aufruf:
  python3 apply_r3men_bed.py [--no-backup] [--strict] DATEI [DATEI ...]
  python3 apply_r3men_bed.py --check DATEI [DATEI ...]     (nur prüfen, nichts ändern)

Gedacht für printer.cfg (V1-Board), printer_v2.cfg (V2-Board, MCU gd32h757)
und die factory*.cfg-Varianten.

Was geändert wird (nur Werte – Pins und alle anderen Zeilen bleiben, wie sie sind):
  - [thermistor R3men_bed]  wird direkt über [heater_bed] eingefügt (bzw. ersetzt)
  - [heater_bed]            sensor_type, PID-Werte, Schwellen, max_temp
  - [stepper_z]             position_endstop / position_max = 265
  - [bed_mesh]              Werte laut R3men-Video (speed 300, probe_count 5,5 …)

Jede geänderte Stelle bekommt darüber eine Kommentarzeile, die mit
"# autom. Task R3men-Heatbed" beginnt (mit altem Wert).
Mehrfaches Ausführen ist unschädlich (idempotent).
"""
import argparse
import re
import shutil
import sys
import time

MARK = "# autom. Task R3men-Heatbed"

THERMISTOR = [
    ("temperature1", "25"), ("resistance1", "100000"),
    ("temperature2", "97"), ("resistance2", "1385"),
    ("temperature3", "248"), ("resistance3", "165"),
]

# Sektion -> Schlüssel -> Sollwert (Reihenfolge = Einfügereihenfolge, falls ein Schlüssel fehlt)
TARGETS = {
    "heater_bed": {
        "sensor_type": "R3men_bed",
        "control": "pid",
        "pid_Kp": "33.651",
        "pid_Ki": "0.975",
        "pid_Kd": "290.238",
        "full_power_threshold": "20.0",
        "zero_power_threshold": "0.45",
        "pid2_pid_Kp": "35.602",
        "pid2_pid_Ki": "0.734",
        "pid2_pid_Kd": "431.674",
        "pid2_full_power_threshold": "20.0",
        "pid2_zero_power_threshold": "0.5",
        "pid2_settle_delta": "1.5",
        "settle_delta": "1.5",
        "smooth_time": "4.5",
        "min_temp": "0",
        "max_temp": "120",
        "min_temp_overshoot": "10",
        "max_temp_overshoot": "10",
    },
    "stepper_z": {
        "position_endstop": "265",
        "position_max": "265",
    },
    "bed_mesh": {
        "speed": "300",
        "move_accel": "5000",
        "samples": "3",
        "lift_speed": "30",
        "wait_before_setup": "0",
        "wait_after_setup": "0",
        "sample_retract_dist": "0.3",
        "horizontal_move_z": "2",
        "mesh_min": "3, 3",
        "mesh_max": "267, 267",
        "probe_count": "5, 5",
        "split_delta_z": "0.01",
        "mesh_pps": "2, 2",
        "move_check_distance": "3",
        "algorithm": "bicubic",
        "fast_horizontal_move_z": "0.5",
        "first_raise_tool_gcode": "SHAKE_Z",
    },
}

SECTION_RE = re.compile(r"^\[([^\]]+)\]\s*([#;].*)?$")
KEY_RE = re.compile(r"^([A-Za-z0-9_]+)\s*[:=]\s*(.*?)\s*$")


def norm(v):
    """Wert ohne Inline-Kommentar, Leerzeichen um Kommas vereinheitlicht."""
    v = re.split(r"\s[#;]", " " + v, maxsplit=1)[0].strip()
    return re.sub(r"\s*,\s*", ", ", v)


def is_mark(line):
    return line.startswith(MARK)


def find_section(lines, name):
    """(start, ende) der Sektion; Ende = nächste Sektion bzw. SAVE_CONFIG-Block (#*#).
    Leer-/Kommentarzeilen direkt vor der nächsten Sektion gehören zur nächsten."""
    start = None
    for i, line in enumerate(lines):
        m = SECTION_RE.match(line.rstrip("\n"))
        if start is None:
            if m and m.group(1).strip() == name:
                start = i
        elif m or line.startswith("#*#"):
            end = i
            while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith(("#", ";"))):
                end -= 1
            return start, end
    if start is None:
        return None
    end = len(lines)
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return start, end


def patch_section(lines, name, targets, log):
    sec = find_section(lines, name)
    if not sec:
        return False
    start, end = sec
    seen = set()
    i = start + 1
    while i < end:
        line = lines[i]
        m = KEY_RE.match(line) if not line[:1].isspace() else None
        if m and m.group(1) in targets and m.group(1) not in seen:
            key, old = m.group(1), m.group(2)
            seen.add(key)
            want = targets[key]
            if norm(old) != norm(want):
                lines[i] = f"{key}: {want}\n"
                note = f"{MARK} (vorher: {norm(old)})\n"
                if i > start + 1 and is_mark(lines[i - 1]):
                    lines[i - 1] = note          # alte Markierung ersetzen
                else:
                    lines.insert(i, note)
                    i += 1
                    end += 1
                log.append(f"  [{name}] {key}: {norm(old)} -> {want}")
        i += 1
    # fehlende Schlüssel am Sektionsende ergänzen
    missing = [k for k in targets if k not in seen]
    for k in missing:
        lines[end:end] = [f"{MARK} (neu)\n", f"{k}: {targets[k]}\n"]
        end += 2
        log.append(f"  [{name}] {k}: (fehlte) -> {targets[k]}")
    return True


def thermistor_block():
    out = [f"{MARK}: Abschnitt neu (Kennlinie R3men Graphite Bed)\n", "[thermistor R3men_bed]\n"]
    out += [f"{k}: {v}\n" for k, v in THERMISTOR]
    return out + ["\n"]


def apply(lines, strict, log):
    # 1) vorhandenen R3men-Thermistor samt Markierung darüber entfernen
    sec = find_section(lines, "thermistor R3men_bed")
    if sec:
        s, e = sec
        while s > 0 and is_mark(lines[s - 1]):
            s -= 1
        del lines[s:e]
        while s < len(lines) and not lines[s].strip():
            del lines[s]

    # 2) Thermistor direkt vor [heater_bed] (vor evtl. Markierung darüber)
    sec = find_section(lines, "heater_bed")
    if not sec:
        raise SystemExit("FEHLER: keine [heater_bed]-Sektion – falsche Datei?")
    s = sec[0]
    while s > 0 and is_mark(lines[s - 1]):
        s -= 1
    lines[s:s] = thermistor_block()

    # 3) Werte setzen
    for name, targets in TARGETS.items():
        if not patch_section(lines, name, targets, log):
            msg = f"keine [{name}]-Sektion – Werte NICHT gesetzt."
            if strict:
                raise SystemExit("FEHLER: " + msg)
            print("WARNUNG: " + msg)

    # 4) SAVE_CONFIG-Block würde Werte überschreiben?
    for name in TARGETS:
        if any(l.rstrip() == f"#*# [{name}]" for l in lines):
            msg = f"Im SAVE_CONFIG-Block (#*#) steht [{name}] – der überschreibt die neuen Werte."
            if strict:
                raise SystemExit("FEHLER: " + msg)
            print("ACHTUNG: " + msg + " Diese #*#-Zeilen bitte löschen.")


def check(lines):
    """Liste der Abweichungen (leer = alles drin)."""
    bad = []
    sec = find_section(lines, "thermistor R3men_bed")
    if not sec:
        bad.append("[thermistor R3men_bed] fehlt")
    else:
        body = {m.group(1): norm(m.group(2)) for l in lines[sec[0] + 1:sec[1]] if (m := KEY_RE.match(l))}
        bad += [f"[thermistor R3men_bed] {k} != {v}" for k, v in THERMISTOR if body.get(k) != v]
    for name, targets in TARGETS.items():
        sec = find_section(lines, name)
        if not sec:
            bad.append(f"[{name}] fehlt")
            continue
        body = {}
        for l in lines[sec[0] + 1:sec[1]]:
            m = KEY_RE.match(l) if not l[:1].isspace() else None
            if m and m.group(1) not in body:
                body[m.group(1)] = norm(m.group(2))
        bad += [f"[{name}] {k}: {body.get(k, '(fehlt)')} != {v}" for k, v in targets.items() if body.get(k) != norm(v)]
        if any(l.rstrip() == f"#*# [{name}]" for l in lines):
            bad.append(f"SAVE_CONFIG-Block enthält [{name}]")
    if not any(is_mark(l) for l in lines):
        bad.append(f"keine Markierung '{MARK}' gefunden")
    return bad


def read(path):
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return lines


def main():
    ap = argparse.ArgumentParser(description="R3men Graphite Bed in Klipper-cfg einspielen (Snapmaker U1)")
    ap.add_argument("cfg", nargs="+", help="printer.cfg, printer_v2.cfg, factory*.cfg …")
    ap.add_argument("--no-backup", action="store_true", help="keine .bak-Datei anlegen (für Firmware-Build)")
    ap.add_argument("--strict", action="store_true", help="bei jeder Unstimmigkeit abbrechen (für Firmware-Build)")
    ap.add_argument("--check", action="store_true", help="nur prüfen; Exit 1, wenn etwas fehlt")
    a = ap.parse_args()

    rc = 0
    for path in a.cfg:
        lines = read(path)
        if a.check:
            bad = check(lines)
            if bad:
                rc = 1
                print(f"FEHLT in {path}:")
                print("\n".join("  " + b for b in bad))
            else:
                print(f"OK: {path} enthält alle R3men-Werte")
            continue
        log = []
        apply(lines, a.strict, log)
        bad = check(lines)
        if bad:
            raise SystemExit(f"FEHLER: {path} nach dem Patchen unvollständig:\n  " + "\n  ".join(bad))
        bak = None
        if not a.no_backup:
            bak = f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
            shutil.copy2(path, bak)
        # in-place schreiben: Rechte/Eigentümer bleiben erhalten
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(lines)
        print(f"OK: {path} angepasst" + (f", Sicherung: {bak}" if bak else ""))
        print("\n".join(log) if log else "  (Werte waren bereits gesetzt)")
    sys.exit(rc)


if __name__ == "__main__":
    main()
