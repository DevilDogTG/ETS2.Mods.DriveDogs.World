#!/usr/bin/env python3
"""
Shade probe: a small test mod, loaded ABOVE World, that lifts daylight shade and the cab interior.

World's dry daylight is Weather_3.9's (night_climate.py only edits rain). Against vanilla 1.62, Weather gives shade
(ambient light) ~16-17% of the light where vanilla gives ~20-22%, and a steeper tone curve (`contrast` ~0.32 vs ~0.27
by day, 0.24-0.27 vs 0.16-0.21 at -4..-7 deg). Shade, building sides and the cab interior go near black in sun
(user, 2026-12-07: "cannot see anything, very dark blend all interior and environment"). Note: per sunny variant
Weather's shade share (~0.13-0.20) is only a little under vanilla's (~0.15-0.20; the pooled means above include vanilla's
overcast skies at 0.5-0.8), so matching vanilla would change little: A uses a fixed floor instead.

The probe ships only def/climate/default/{nice,bad}.sii: World's climate (Weather_3.9's file + world/climate.yaml)
with these edits, in every sun profile with low_elevation >= MIN_ELEVATION (night untouched), every variant:
  A  ambient     raised so ambient / (ambient + diffuse) (luminance) reaches SHADE_SHARE (shade at least 1/3 of
                 the sunlit side at 0.25; overcast variants are already above it); RGB scaled together, colour
                 kept; never lowered, at most AMBIENT_MAX_GAIN x.
  B  contrast    moved CONTRAST_MIX of the way down to vanilla's mean for the same profile, never raised.
Two archives, so B can be judged on its own: `a` (A only) and `ab` (A + B). Enable one at a time, above World.
Values are a starting point for the playtest; the result moves into night_climate.py.

usage: python tools/shade_probe.py [--out DIR]   (default: the host's output folder, `hostcfg.py output <repo> local`)
"""
from __future__ import annotations

import argparse
import pathlib
import statistics
import struct
import subprocess
import sys
import zipfile

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import night_climate as nc  # noqa: E402  (source lookup, parsing helpers, megapack imports)
from siiedit import SiiFile, text_value  # noqa: E402

VERSION = "0.1"
MIN_ELEVATION = -4.0      # the -4 deg profile (dusk/dawn, the Bari report at ~-2 deg) and every profile above it
SHADE_SHARE = 0.25        # sunny variants: Weather ~0.13-0.20, vanilla ~0.15-0.20
AMBIENT_MAX_GAIN = 2.0
CONTRAST_MIX = 0.5
FILES = nc.FILES
PROBES = {"a": ("A: shade light", False), "ab": ("A+B: shade light + softer contrast", True)}


def hexf(x: float) -> str:
    return "&" + struct.pack(">f", x).hex()


def rgb(v: str) -> list[float]:
    return [nc.num(x) for x in v.strip().strip("()").split(",")]


def profiles(sii: SiiFile) -> list[str]:
    return [u for u in sii.order if sii.units[u].type == "sun_profile"]


def set_values(sii: SiiFile, unit: str, ops: dict) -> None:
    """`set` on attributes that exist, without SiiFile.edit's re-index per value (~76k lines, thousands of values).
    Line count is unchanged; call sii._index() once after the last call."""
    u = sii.unit(unit)
    rows = {k: i for i, k, _ in u.attrs}
    for key, v in ops.items():
        if key not in rows:
            sys.exit(f"{unit}: set {key}: attribute not present")
        sii.lines[rows[key]] = f"{sii._indent(u)}{key}: {text_value(v)}"


def world_climate(rel: str) -> SiiFile:
    """Weather_3.9's file with World's own edits (world/climate.yaml), as World 1.9.0 ships it."""
    sii = SiiFile.read(nc.source_dir() / rel)
    edits = yaml.safe_load((nc.ROOT / "world" / "climate.yaml").read_text(encoding="utf-8")).get(rel, {})
    for unit, ops in edits.items():
        if set(ops) != {"set"}:
            sys.exit(f"{rel} {unit}: only `set` edits are expected in world/climate.yaml")
        set_values(sii, unit, ops["set"])
    sii._index()
    return sii


def vanilla_means(rel: str) -> list[tuple[float, float]]:
    """Per profile: (low_elevation, mean contrast) of vanilla 1.62's same file."""
    sii = SiiFile.read(nc.reference_root(nc.repo_game(nc.ROOT)) / "base" / "1.62" / rel)
    out = []
    for u in profiles(sii):
        a = nc.arrays(sii, u)
        out.append((round(nc.num(sii.values(u, "low_elevation")[0]), 1),
                    statistics.mean(nc.num(v) for v in a["contrast"].values())))
    return out


def probe(rel: str, with_contrast: bool, report: list[str]) -> str:
    sii = world_climate(rel)
    van = vanilla_means(rel)
    units = profiles(sii)
    if len(units) != len(van):
        sys.exit(f"{rel}: {len(units)} profiles vs vanilla's {len(van)}; match by elevation first")
    gains, contrasts = [], 0
    for unit, (v_elev, v_contrast) in zip(units, van):
        elev = round(nc.num(sii.values(unit, "low_elevation")[0]), 1)
        if elev != v_elev:
            sys.exit(f"{rel} {unit}: elevation {elev} vs vanilla's {v_elev} at the same position")
        if elev < MIN_ELEVATION:
            continue
        a = nc.arrays(sii, unit)
        ops: dict[str, str] = {}
        for i, amb in a["ambient"].items():
            am, di = nc.lum(amb), nc.lum(a["diffuse"][i])
            if am <= 0 or di <= 0 or am / (am + di) >= SHADE_SHARE:
                continue
            gain = min(SHADE_SHARE * di / (1 - SHADE_SHARE) / am, AMBIENT_MAX_GAIN)
            ops[f"ambient[{i}]"] = "(" + ", ".join(hexf(c * gain) for c in rgb(amb)) + ")"
            gains.append(gain)
        if with_contrast:
            for i, c in a["contrast"].items():
                c = nc.num(c)
                if c > v_contrast:
                    ops[f"contrast[{i}]"] = hexf(c - CONTRAST_MIX * (c - v_contrast))
                    contrasts += 1
        if ops:
            set_values(sii, unit, ops)
    sii._index()
    report.append(f"  {rel}: {len(gains)} ambient values raised (gain median {statistics.median(gains):.2f}, "
                  f"max {max(gains):.2f}, {sum(g >= AMBIENT_MAX_GAIN for g in gains)} capped), {contrasts} contrast values softened")
    return sii.text()


def manifest(key: str, label: str) -> str:
    return f"""SiiNunit
{{
mod_package : .package_name
{{
\tpackage_version: "{VERSION}"
\tdisplay_name: "DriveDogs: World shade probe {key.upper()}"
\tauthor: "DevilDogTG"
\tcategory[]: "graphics"
\tcategory[]: "weather_setup"
\tdescription_file: "description.txt"
}}
}}
"""


def description(label: str) -> str:
    return (f"Test build ({label}). Load ABOVE DriveDogs: World 1.9.0; enable only one shade probe.\n"
            f"Lifts daylight shade and the cab interior (sun from {MIN_ELEVATION:g} deg up). Night unchanged.\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=pathlib.Path)
    args = ap.parse_args()
    out = args.out or pathlib.Path(subprocess.run(
        [sys.executable, str(nc.SKILL / "hostcfg.py"), "output", str(nc.ROOT), "local"],
        capture_output=True, text=True, check=True).stdout.strip())
    out.mkdir(parents=True, exist_ok=True)
    for key, (label, with_contrast) in PROBES.items():
        report: list[str] = []
        files = {rel: probe(rel, with_contrast, report) for rel in FILES}
        path = out / f"drivedog_world_shade_probe_{key}_v{VERSION}.scs"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.sii", manifest(key, label))
            z.writestr("description.txt", description(label))
            for rel, text in files.items():
                z.writestr(rel, text)
        print(f"{path}  ({label})")
        print("\n".join(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
