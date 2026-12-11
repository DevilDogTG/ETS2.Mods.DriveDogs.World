#!/usr/bin/env python3
"""
Generates World's take on Workshop 2893480838 (people at bus stops; manifest version 1.00, last updated 2022-11-26)
into overrides/: the current base game's bus-stop models with the mod's locators added. The mod's own models are
never merged. They are 2022 re-exports of 28 base-game models: they put back the old shared road materials and
some old geometry, and they drop 1.61's cutscene locators. Its 6 textures are the base game's images in the old
encoding. So only its locators (people, a parked bus, a lamp) are carried, per part, onto the base model of the
same path. Base geometry, materials (.pmd) and existing locators stay as they are. The mod's definitions (mover
groups and hookups, parked bus, lamp: new files, unit names unchanged) are copied to world/units/, as they are
except the parked bus: its two named models become the vehicle type "bus" (ADR-0011, `retype_parked_bus`).
Decisions: plan world-bus-stop-people.

It also gives the base game's standalone bus shelters people of their own (plan world-shelter-people): the
hand-reviewed world/bus_stop_layouts.yaml (drafted by tools/draft_shelter_layouts.py) lists, per shelter model, the
locators to add to the part that is visible in each group of the model's variants. They use the mod's `nbst_*`
mover hookups. Each entry records the model's geometry fingerprint and its variant -> part map: a game update that
changes either is an error, and that model's layout needs a new draft and review.

Outputs: overrides/<path>.pmg for each of the mod's models and each layout's shelter (git-ignored: regenerate with
this tool), world/units/<path> for each of the mod's .sii files (committed), and the manifest world/bus_stop_people.tsv
(base sha256; the mod's sha256, or for a layout `layout:` + the sha256 of its entry; locators added per part or
"new file"; output sha256).

usage: python tools/bus_stop_people.py [--check] [--coverage]
  --check: rebuild the models in memory and fail if the manifest or the overrides on disk are out of date.
  --coverage: also list the base game's shelter models (model2/building/bus_stops/) that have no layout yet.
After a game update: extract the new base, bump base_game.version, rerun this tool. A model or part the base no
longer has is an error, and so is a shelter whose geometry or variants changed since its layout was reviewed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import math
import pathlib
import re
import struct
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = pathlib.Path.home() / ".agent-brains/profiles/scs-mod-developer/skills/megapack/scripts"
sys.path.insert(0, str(SKILL))
from megapack import base_dir as base_ref_dir, reference_root, repo_game, ref_fetch, ref_list, ref_path  # noqa: E402
from pmg import Locator, Pmg, token  # noqa: E402

MOD_ID, MOD_VERSION = "2893480838", "1.00"   # <reference root>/workshop/<id>/<version>/ (extract-reference)
MANIFEST = ROOT / "world" / "bus_stop_people.tsv"
OVERRIDES = ROOT / "overrides"
UNITS = ROOT / "world" / "units"             # shared with tools/harvest_brands.py (def/vehicle/); paths from the manifest
LAYOUTS = ROOT / "world" / "bus_stop_layouts.yaml"
HOOKUPS = UNITS / "unit" / "hookup" / "mover_hookup.nbst.sii"
SHELTERS = "model2/building/bus_stops/"
MODEL_DIRS = ("prefab/", "prefab2/", SHELTERS)   # where the outputs live; stale ones are looked for here only


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


PARKED_BUS = "unit/hookup/parked_vehicle.nbst.sii"
PARKED_BUS_MODELS = b'\tallowed_vehicle[]: "traffic.opalin"\n\tallowed_vehicle[]: "traffic.tourliner"\n'
PARKED_BUS_TYPE = (
    b"\t# The bus vehicle type, not named models: the game's own coaches alone, plus the traffic pack's buses when\n"
    b"\t# DriveDogs AI Traffic Pack is loaded, with no reference between the two mods (ADR-0011). Busy Bus Stations\n"
    b"\t# named traffic.opalin and traffic.tourliner.\n"
    b'\tallowed_vehicle[]: "bus"\n')


def retype_parked_bus(data: bytes) -> bytes:
    """The mod's parked bus allows two old named models; World allows the whole bus vehicle type (ADR-0011)."""
    if data.replace(b"\r\n", b"\n").count(PARKED_BUS_MODELS) != 1:
        sys.exit(f"{PARKED_BUS}: the mod's allowed_vehicle lines changed — review retype_parked_bus")
    return data.replace(b"\r\n", b"\n").replace(PARKED_BUS_MODELS, PARKED_BUS_TYPE)


def same(a: Locator, b: Locator) -> bool:
    return a.name == b.name and a.hookup == b.hookup and all(abs(x - y) < 1e-4 for x, y in zip(a.position, b.position))


class Inputs:
    def __init__(self) -> None:
        ref = reference_root(repo_game(ROOT))
        mp = yaml.safe_load((ROOT / "megapack.yaml").read_text(encoding="utf-8"))
        self.base = base_ref_dir(ref, mp["base_game"]["version"])
        self.mod = ref / "workshop" / MOD_ID / MOD_VERSION
        for d, how in [(self.base, "extract-reference base"), (self.mod, f"extract-reference workshop {MOD_ID}")]:
            if not d.is_dir():
                sys.exit(f"missing {d} — {how}")
        # a model a merged source also ships would need its locators carried onto that winner instead
        self.shipped: dict[str, str] = {}
        for s in yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))["sources"]:
            for row in csv.reader((ROOT / "lock" / f"{s['id']}.tsv").read_text(encoding="utf-8").splitlines(),
                                  delimiter="\t"):
                if row and not row[0].startswith("#") and row[0] != "path":
                    self.shipped[row[0].lower()] = s["id"]


def pmd_variants(data: bytes, parts: list[str]) -> dict[str, list[str]]:
    """Visible parts per variant, from a .pmd (format 4): variant -> part names whose `visible` attribute is set."""
    (ver, _nmat, _nlook, _npiece, nvar, npart, nattr, vsize, _mblk, _o_look, o_var, o_pattr, o_aval, o_attr,
     _o_mat, _o_mdat) = struct.unpack_from("<16I", data, 0)
    if ver != 4 or npart != len(parts):
        raise ValueError(f"pmd version {ver} / {npart} parts, expected 4 / {len(parts)}")
    names = [token(struct.unpack_from("<Q", data, o_var + 8 * i)[0]) for i in range(nvar)]
    ranges = [struct.unpack_from("<2I", data, o_pattr + 8 * i) for i in range(npart)]
    attrs = [(token(struct.unpack_from("<Q", data, o_attr + 16 * i)[0]),) + struct.unpack_from("<2I", data, o_attr + 16 * i + 8)
             for i in range(nattr)]
    out = {}
    for v, name in enumerate(names):
        out[name] = [parts[p] for p, (a, b) in enumerate(ranges)
                     if any(attrs[k][0] == "visible" and struct.unpack_from("<I", data, o_aval + v * vsize + attrs[k][2])[0]
                            for k in range(a, b))]
    return out


def layout_locators(rel: str, entry: dict, pm: Pmg, pmd: bytes, hookups: set[str]) -> dict[str, list[Locator]]:
    """The locators a reviewed layout adds, per part, after checking that it still fits the base model."""
    redo = f"rerun tools/draft_shelter_layouts.py on it, review, and update {LAYOUTS.relative_to(ROOT).as_posix()}"
    if pm.geometry_fingerprint() != entry["fingerprint"]:
        sys.exit(f"{rel}: the base model's geometry changed since its layout was reviewed — {redo}")
    vis = pmd_variants(pmd, [p[0] for p in pm.parts])
    want = entry["variants"]
    if set(vis) != set(want):
        sys.exit(f"{rel}: its variants are now {sorted(vis)}, the layout has {sorted(want)} — {redo}")
    for part in entry["parts"]:
        shown = sorted(v for v in vis if part in vis[v])
        if shown != sorted(v for v in want if want[v] == part):
            sys.exit(f"{rel}: part {part} is visible in {shown}, not in the layout's variants for it — {redo}")
    have = {l.name for l in pm.locators}
    out: dict[str, list[Locator]] = {}
    for part, locs in entry["parts"].items():
        seen: set[str] = set()
        for l in locs:
            if l["hookup"] not in hookups:
                sys.exit(f"{rel} {part} {l['name']}: hookup {l['hookup']} is not in {HOOKUPS.relative_to(ROOT).as_posix()}")
            if l["name"] in seen or l["name"] in have:
                sys.exit(f"{rel} {part}: locator name {l['name']} is used twice")
            seen.add(l["name"])
            half = math.radians(l["yaw"]) / 2   # about +y; a person with no rotation faces -z
            out.setdefault(part, []).append(Locator(l["name"], tuple(float(x) for x in l["pos"]), l["hookup"],
                                                    rotation=(math.cos(half), 0.0, math.sin(half), 0.0)))
    return out


def dest(rel: str) -> pathlib.Path:
    return (UNITS if rel.endswith(".sii") else OVERRIDES) / rel


def build(i: Inputs) -> tuple[list[list[str]], dict[str, bytes], list[str]]:
    """Manifest rows [path, base sha, mod sha, added], output bytes per path, report lines."""
    rows, outs, report = [], {}, []
    for f in sorted(i.mod.rglob("*.sii")):
        rel = f.relative_to(i.mod).as_posix()
        if rel == "manifest.sii":
            continue
        if (i.base / rel).is_file() or rel.lower() in i.shipped:
            sys.exit(f"{rel} is a base or source file — carry the mod's units onto it as edits instead")
        data = f.read_bytes()
        outs[rel] = retype_parked_bus(data) if rel == PARKED_BUS else data
        rows.append([rel, "", sha(data), "new file, bus type" if rel == PARKED_BUS else "new file"])
    pmgs = sorted(i.mod.rglob("*.pmg"))
    ref_fetch(i.base, [f.relative_to(i.mod).as_posix() for f in pmgs])   # base models are fetched on demand
    for f in pmgs:
        rel = f.relative_to(i.mod).as_posix()
        if rel.lower() in i.shipped:
            sys.exit(f"{rel} is shipped by source {i.shipped[rel.lower()]} — carry the locators onto that winner first")
        base_file = ref_path(i.base, rel)
        if not base_file.is_file():
            sys.exit(f"{rel}: the base game ({i.base.name}) has no such model any more")
        mod_data, base_data = f.read_bytes(), base_file.read_bytes()
        mod, base = Pmg(mod_data, rel), Pmg(base_data, f"base {rel}")
        have = base.part_locators()
        added: dict[str, list[Locator]] = {}
        for part, locs in mod.part_locators().items():
            new = [l for l in locs if not any(same(l, b) for b in have.get(part, []))]
            if len(new) < len(locs):
                report.append(f"keep  {rel} {part}: {len(locs) - len(new)} locator(s) already in the base")
            if new:
                added[part] = new
        outs[rel] = base.with_locators(added)   # raises if the base lacks a part
        rows.append([rel, sha(base_data), sha(mod_data), ";".join(f"{p}:{len(l)}" for p, l in sorted(added.items()))])

    layouts = yaml.safe_load(LAYOUTS.read_text(encoding="utf-8"))["models"]
    hookups = {h for line in HOOKUPS.read_text(encoding="utf-8").splitlines()
               if (h := line.partition("mover_hookup :")[2].strip())}
    ref_fetch(i.base, [r for rel in layouts for r in (rel, rel[:-4] + ".pmd")])
    for rel, entry in sorted(layouts.items()):
        if rel in outs or rel.lower() in i.shipped:
            sys.exit(f"{rel} already comes from the mod or a source — carry its layout onto that file instead")
        base_file = ref_path(i.base, rel)
        if not base_file.is_file():
            sys.exit(f"{rel}: the base game ({i.base.name}) has no such model any more")
        base_data = base_file.read_bytes()
        base = Pmg(base_data, f"base {rel}")
        added = layout_locators(rel, entry, base, ref_path(i.base, rel[:-4] + ".pmd").read_bytes(), hookups)
        outs[rel] = base.with_locators(added)
        rows.append([rel, sha(base_data), "layout:" + sha(yaml.safe_dump(entry, sort_keys=True).encode("utf-8")),
                     ";".join(f"{p}:{len(l)}" for p, l in sorted(added.items()))])
    i.unlaid = [r for r in ref_list(i.base, SHELTERS, ".pmg")
                if r not in layouts and not re.search(r"_lod\d\.pmg$", r)]   # LODs are not placed on their own
    report.append(f"shelter layouts: {len(layouts)} of {len(layouts) + len(i.unlaid)} models in {SHELTERS} "
                  f"(--coverage lists the rest)")
    return rows, outs, report


def read_manifest() -> tuple[list[list[str]], dict[str, str]]:
    rows, outs = [], {}
    if MANIFEST.is_file():
        for row in csv.reader(MANIFEST.read_text(encoding="utf-8").splitlines(), delimiter="\t"):
            if row and not row[0].startswith("#") and row[0] != "path":
                rows.append(row[:4])
                outs[row[0]] = row[4]
    return rows, outs


def write_manifest(rows: list[list[str]], outs: dict[str, bytes]) -> None:
    lines = ["# GENERATED by tools/bus_stop_people.py — do not edit by hand.",
             "path\tbase_sha256\tmod_sha256\tlocators_added\toutput_sha256"]
    lines += ["\t".join(r + [sha(outs[r[0]])]) for r in rows]
    MANIFEST.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def stale(outs: dict[str, bytes]) -> list[pathlib.Path]:
    """Files this tool wrote before but no longer produces: model overrides, and unit files in the old manifest."""
    found = []
    for top in MODEL_DIRS:
        for f in (OVERRIDES / top).rglob("*.pmg"):
            if f.relative_to(OVERRIDES).as_posix() not in outs:
                found.append(f)
    found += [dest(r[0]) for r in read_manifest()[0]
              if r[0].endswith(".sii") and r[0] not in outs and dest(r[0]).is_file()]
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--coverage", action="store_true")
    args = ap.parse_args()
    i = Inputs()
    rows, outs, report = build(i)
    for r in report:
        print(r)
    if args.coverage:
        for r in i.unlaid:
            print(f"no layout  {r}")
    models = [r for r in rows if r[0].endswith(".pmg")]
    total = sum(int(n) for r in models for n in (x.split(":")[1] for x in r[3].split(";") if x))
    print(f"{len(models)} models, {total} locators added; {len(rows) - len(models)} unit files")

    if args.check:
        old_rows, old_outs = read_manifest()
        problems = []
        if old_rows != rows:
            problems.append(f"{MANIFEST.relative_to(ROOT)} inputs changed (base game or the mod)")
        for rel, data in outs.items():
            f = dest(rel)
            if old_outs.get(rel) != sha(data) or not f.is_file() or sha(f.read_bytes()) != sha(data):
                problems.append(f"{f.relative_to(ROOT).as_posix()} missing or changed")
        problems += [f"{f.relative_to(ROOT).as_posix()} is not produced by this tool any more" for f in stale(outs)]
        for p in problems[:20]:
            print("OUT OF DATE  " + p)
        print("up to date" if not problems else f"{len(problems)} problem(s) — rerun tools/bus_stop_people.py")
        return 1 if problems else 0

    for f in stale(outs):
        f.unlink()
        print(f"removed stale {f.relative_to(ROOT).as_posix()}")
    for rel, data in outs.items():
        f = dest(rel)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    write_manifest(rows, outs)
    print(f"wrote {MANIFEST.relative_to(ROOT)}, {len(models)} models to overrides/, "
          f"{len(rows) - len(models)} unit files to world/units/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
