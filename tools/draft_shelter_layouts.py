#!/usr/bin/env python3
"""
Drafts people layouts for the base game's standalone bus shelters (plan world-shelter-people, ADR-0003 follow-up).

For each shelter model it finds the benches in the geometry, puts sitting and standing people (Busy Bus Stations'
`nbst_*` mover hookups, shipped in world/units/) on and beside them, and writes:
  - bus_stop_layouts.draft.yaml: the same format as world/bus_stop_layouts.yaml (hand-reviewed, committed), which
    tools/bus_stop_people.py reads. Review the draft, fix it, then copy the model's entry into the committed file;
  - one top-view + front-view PNG per model and layout, for that review.
Output goes to <build output>/../review/shelters/ (this host's output_root) unless --out is given. Nothing in the
repo is written.

How a draft is made (calibrated on Busy Bus Stations' bus_station_03b1_small_tmpl, whose people the mod placed by
hand: seat top 0.60-0.65 m, people at y 0.21 = pavement, sitting and standing on the bench line):
  - seat = a flat, upward-facing surface 0.25-0.95 m high, at least 0.9 m long and 0.2-0.8 m deep, under a roof
    (geometry above 2 m). Long axis by PCA, so turned benches work too;
  - front = the side without a back wall behind the seat; if the wall test cannot tell, the side towards the roof's
    centre. Undecided or conflicting cases are flagged for the review;
  - sitting locator: on the seat's centre line, every 0.8 m (0.6 m overlapped in game), y = seat top - 0.40;
  - standing locator, on the floor where nothing is within 0.25 m: on the bench line past the bench ends (inside the
    shelter, then outside its side), then in rows 0.55 / 0.95 m in front of the seat, but never in front of a
    sitter (dev.1 in game: standers there hid the sitters) and never hidden (nothing solid 0.35 / 0.7 m in front of
    the spot; dev.2: a stander behind a side post); any two people at least 0.8 m apart. Fewer free spots than 5 ->
    fewer people, never squeezed;
  - a person with no rotation faces -z: yaw = atan2(-fx, -fz) for the front direction f;
  - per shelter: 5 people on a dry day (2 `ns` all day + 3 `ds` day only), the 2 `ns` at night, 3 `dr` on a rainy
    day and 1 `nr` on a rainy night, on 5 distinct spots (rain reuses the first spots). Men and women alternate.
Locators only show while their part is visible, so each layout goes on a part visible in exactly the variants that
share it (the model's .pmd says which parts each variant shows).

A model already in world/bus_stop_layouts.yaml keeps its reviewed variant -> part map (--fresh ignores it): each
part's people are drafted once, against the geometry of every variant that shares the part.

usage: python tools/draft_shelter_layouts.py [MODEL ...] [--out DIR] [--fresh]
  MODEL: a model path such as model2/building/bus_stops/bus_stop_01_de.pmg, or a bare name in that folder.
  Default: the phase-1 shelters.
"""
from __future__ import annotations

import argparse
import math
import pathlib
import sys
from collections import Counter, deque

import numpy as np
import yaml
from PIL import Image, ImageDraw

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = pathlib.Path.home() / ".agent-brains/profiles/scs-mod-developer/skills/megapack/scripts"
sys.path.insert(0, str(SKILL))
from hostcfg import output_dir  # noqa: E402
from megapack import base_dir as base_ref_dir, reference_root, repo_game, ref_fetch, ref_path  # noqa: E402
from pmg import Pmg  # noqa: E402
from bus_stop_people import LAYOUTS, SHELTERS, pmd_variants  # noqa: E402

PHASE1 = ["bus_stop_01_de", "bus_stop_07_poc", "bus_stop_02_poc", "bus_stop_01_nl_lux", "bus_stop_01_gr",
          "bus_stop_02_fi_balt", "bus_stop_03_ibe", "bus_tram_stop_01_at", "bus_stop_04_ibe", "bus_stop_01_tr_blke",
          "bus_stop_01_poc"]

CELL = 0.05                     # seat raster (m)
GAP_CELLS = 6                   # seat pieces at one height join across gaps up to this many cells (0.3 m)
SEAT_Y = (0.25, 0.95)
SEAT_LEN, SEAT_DEPTH = 0.9, (0.2, 0.8)
ROOF_Y = 2.0
SIT_DROP = 0.40                 # seat top - sitting locator
SEAT_PITCH = 0.8               # seated people need ~0.8 m; 0.6 m overlapped in game (dev.1)
STAND_FRONT = 0.55              # floor sample for standing spots, from the seat's front edge
STAND_ROWS = (0.55, 0.95)       # standing rows, from the seat's front edge (at most about 1 m: kerb)
STAND_PITCH = 0.7               # spacing along a row
STAND_ROW_EXTRA = 1.0           # rows reach this far past the bench ends
STAND_END = 0.45                # standing spot on the bench line, past the bench end
STAND_OUT = (0.8, 1.6)          # further standing spots on the bench line beyond that (outside the shelter's side)
SIT_CLEAR = 0.75                # no stander in front of a sitter closer than this along the bench,
SIT_REACH = 1.5                 # ... up to this far in front of the sitter (further away hides nobody)
HIDE_CHECK = (0.35, 0.7)        # a standing spot needs these points in front of it free too (not behind a post)
MIN_GAP = 0.8                   # between any two people (0.6 m overlapped in game, dev.1)
CLEAR_R, CLEAR_Y = 0.25, (0.15, 1.8)
HEAD_R, HEAD_Y = 0.05, (0.15, 0.8)   # a seat's centre line needs this free above its top (else it is no seat)
SEAT_SLIDE = 0.05               # a seat too close to a base-game person slides along the bench in these steps
# People the base game places itself at a model's placements (movers and static figures), model space (x, z), from
# the 1.62 map scan. Ours keep MIN_GAP from every one (no overlap at any placement); standing in front of one is
# a last choice. dev.4: two static women at Edirne sat on / stood in front of ours.
AVOID = {
    "bus_stop_01_tr_blke": [(1.15, -0.84), (0.31, 0.68), (-0.1, -0.81), (-0.8, -1.97), (3.43, -1.97), (0.39, -1.4),
                            (2.29, -1.73), (-0.36, -1.11), (-1.94, -1.73), (0.15, 0.73), (-0.34, -1.65), (1.33, -1.27),
                            (-0.15, -0.69), (-3.74, -0.44), (3.59, -1.67), (1.27, -0.95), (0.46, -0.82), (-0.66, -1.23),
                            (3.57, -1.23)],
}
PLAN = [("ns", 0), ("ns", 1), ("ds", 2), ("ds", 3), ("ds", 4), ("dr", 0), ("dr", 1), ("dr", 2), ("nr", 0)]


# ---------------------------------------------------------------------------------------------------- model data
def part_triangles(pm: Pmg) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Per part: triangle corners (N, 3, 3) and unit normals (N, 3), facing the way the vertex normals do."""
    out = {}
    for name, pcount, pfirst, _lc, _lf in pm.parts:
        tris, nrms = [], []
        for p in pm.pieces[pfirst:pfirst + pcount]:
            edges, verts, stride, pos, nrm, index = p[0], p[1], p[15], p[16], p[17], p[24]
            raw = np.frombuffer(pm.data, dtype=np.uint8, count=verts * stride, offset=pos).reshape(verts, stride)
            v = raw[:, :12].copy().view("<f4").reshape(verts, 3)
            idx = np.frombuffer(pm.data, dtype="<u2", count=edges, offset=index).reshape(-1, 3)
            t = v[idx]
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
            if nrm >= 0:
                vn = np.frombuffer(pm.data, dtype=np.uint8, count=verts * stride, offset=nrm).reshape(verts, stride)
                vn = vn[:, :12].copy().view("<f4").reshape(verts, 3)[idx].sum(axis=1)
                n *= np.where((n * vn).sum(axis=1) < 0, -1.0, 1.0)[:, None]
            tris.append(t)
            nrms.append(n)
        if tris:
            out[name] = (np.concatenate(tris), np.concatenate(nrms))
    return out


def collision(part: str) -> bool:
    return "col" in part


# ------------------------------------------------------------------------------------------------------- geometry
def in_tri_2d(px: np.ndarray, pz: np.ndarray, t: np.ndarray) -> np.ndarray:
    (ax, az), (bx, bz), (cx, cz) = t[0, [0, 2]], t[1, [0, 2]], t[2, [0, 2]]
    d1 = (px - bx) * (az - bz) - (ax - bx) * (pz - bz)
    d2 = (px - cx) * (bz - cz) - (bx - cx) * (pz - cz)
    d3 = (px - ax) * (cz - az) - (cx - ax) * (pz - az)
    neg = (d1 < 0) | (d2 < 0) | (d3 < 0)
    pos = (d1 > 0) | (d2 > 0) | (d3 > 0)
    return ~(neg & pos)


def seg_dist(px, pz, a, b) -> np.ndarray:
    """Distance in xz from point (px, pz) to segments a-b, a and b of shape (N, 2)."""
    ab = b - a
    t = np.clip(((px - a[:, 0]) * ab[:, 0] + (pz - a[:, 1]) * ab[:, 1]) / np.maximum((ab ** 2).sum(1), 1e-12), 0, 1)
    return np.hypot(a[:, 0] + t * ab[:, 0] - px, a[:, 1] + t * ab[:, 1] - pz)


def near_tris(tris: np.ndarray, x: float, z: float, r: float) -> np.ndarray:
    """Triangles whose xz footprint comes within r of (x, z)."""
    if not len(tris):
        return np.zeros(0, bool)
    xz = tris[:, :, [0, 2]]
    d = np.minimum.reduce([seg_dist(x, z, xz[:, i], xz[:, (i + 1) % 3]) for i in range(3)])
    a, b, c = xz[:, 0], xz[:, 1], xz[:, 2]
    s1 = (x - b[:, 0]) * (a[:, 1] - b[:, 1]) - (a[:, 0] - b[:, 0]) * (z - b[:, 1])
    s2 = (x - c[:, 0]) * (b[:, 1] - c[:, 1]) - (b[:, 0] - c[:, 0]) * (z - c[:, 1])
    s3 = (x - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (z - a[:, 1])
    inside = ~(((s1 < 0) | (s2 < 0) | (s3 < 0)) & ((s1 > 0) | (s2 > 0) | (s3 > 0)))
    return inside | (d < r)


class Scene:
    """The visible geometry of one variant: base parts (locator hosts) plus the optional `_` add-on parts."""

    def __init__(self, geo: dict, parts: list[str]):
        self.parts = [p for p in parts if p in geo and not collision(p)]
        self.base = [p for p in self.parts if not p.startswith("_")]
        self.addons = [p for p in geo if p.startswith("_") and not collision(p)]
        self.tris = np.concatenate([geo[p][0] for p in self.parts]) if self.parts else np.zeros((0, 3, 3))
        self.nrms = np.concatenate([geo[p][1] for p in self.parts]) if self.parts else np.zeros((0, 3))
        self.owner = np.concatenate([[i] * len(geo[p][0]) for i, p in enumerate(self.parts)]) if self.parts else []
        self.obst = np.concatenate([self.tris] + [geo[p][0] for p in self.addons]) if len(self.tris) else self.tris
        ymin, ymax = self.tris[:, :, 1].min(axis=1), self.tris[:, :, 1].max(axis=1)
        self.roof = self.tris[ymin > ROOF_Y]
        self.ymin, self.ymax = ymin, ymax

    def roofed(self, x: float, z: float) -> bool:
        return bool(len(self.roof)) and bool(near_tris(self.roof, x, z, 0.0).any())

    def clear(self, x: float, z: float, ground: float) -> bool:
        lo, hi = ground + CLEAR_Y[0], ground + CLEAR_Y[1]
        ys = self.obst[:, :, 1]
        cand = (ys.max(axis=1) > lo) & (ys.min(axis=1) < hi)
        return not near_tris(self.obst[cand], x, z, CLEAR_R).any()

    def headroom(self, c: np.ndarray, u: np.ndarray, v: np.ndarray, length: float, depth: float, top: float) -> bool:
        """A seat has room to sit: along one half of its depth (front or back: a backrest may lean over the other),
        most of the line is free of geometry HEAD_Y above its top (dev.3: an ad panel's bottom frame passed as a
        bench, the panel standing right on it)."""
        lo, hi = top + HEAD_Y[0], top + HEAD_Y[1]
        ys = self.obst[:, :, 1]
        tris = self.obst[(ys.max(axis=1) > lo) & (ys.min(axis=1) < hi)]
        offs = np.linspace(-0.3, 0.3, 7) * length
        for side in (1, -1):
            line = c + v * side * depth / 4
            hit = sum(bool(near_tris(tris, *(line + u * o), HEAD_R).any()) for o in offs)
            if hit <= len(offs) // 2:
                return True
        return False

    def ground(self, x: float, z: float) -> float:
        """Top of the highest upward surface below seat height at (x, z); 0 when there is none."""
        up = (self.nrms[:, 1] > 0.9) & (self.ymax < SEAT_Y[0])
        hit = self.tris[up][near_tris(self.tris[up], x, z, 0.0)]
        return float(hit[:, :, 1].max()) if len(hit) else 0.0

    def benches(self) -> list[dict]:
        up = (self.nrms[:, 1] > 0.9) & (self.ymin >= SEAT_Y[0]) & (self.ymax <= SEAT_Y[1]) & (self.ymax - self.ymin < 0.03)
        idx = np.nonzero(up)[0]
        if not len(idx):
            return []
        t = self.tris[idx]
        x0, z0 = t[:, :, 0].min() - CELL, t[:, :, 2].min() - CELL
        nx = int((t[:, :, 0].max() - x0) / CELL) + 2
        nz = int((t[:, :, 2].max() - z0) / CELL) + 2
        top = np.full((nx, nz), np.nan)
        own = np.full((nx, nz), -1)
        for k, tri in zip(idx, t):
            i0, i1 = int((tri[:, 0].min() - x0) / CELL), int((tri[:, 0].max() - x0) / CELL) + 1
            j0, j1 = int((tri[:, 2].min() - z0) / CELL), int((tri[:, 2].max() - z0) / CELL) + 1
            ii, jj = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1), indexing="ij")
            px, pz = x0 + (ii + 0.5) * CELL, z0 + (jj + 0.5) * CELL
            m = in_tri_2d(px, pz, tri)
            y = tri[:, 1].max()
            sel = (ii[m], jj[m])
            better = np.isnan(top[sel]) | (top[sel] < y)
            top[sel[0][better], sel[1][better]] = y
            own[sel[0][better], sel[1][better]] = self.owner[k]
        seen = np.zeros_like(own, bool)
        found = []
        for i in range(nx):
            for j in range(nz):
                if seen[i, j] or np.isnan(top[i, j]):
                    continue
                comp, q = [], deque([(i, j)])
                seen[i, j] = True
                while q:                            # seats split by armrests or gaps join across up to SEAT_GAP
                    a, b = q.popleft()
                    comp.append((a, b))
                    c0, c1, d0, d1 = max(a - GAP_CELLS, 0), min(a + GAP_CELLS + 1, nx), max(b - GAP_CELLS, 0), min(b + GAP_CELLS + 1, nz)
                    win = top[c0:c1, d0:d1]
                    hit = ~seen[c0:c1, d0:d1] & ~np.isnan(win) & (np.abs(win - top[a, b]) < 0.03)
                    for c, d in zip(*np.nonzero(hit)):
                        seen[c0 + c, d0 + d] = True
                        q.append((c0 + c, d0 + d))
                if len(comp) < 20:
                    continue
                ci = np.array(comp)
                pts = np.stack([x0 + (ci[:, 0] + 0.5) * CELL, z0 + (ci[:, 1] + 0.5) * CELL], axis=1)
                ctr = pts.mean(axis=0)
                w, vec = np.linalg.eigh(np.cov((pts - ctr).T))
                u = vec[:, 1] / np.linalg.norm(vec[:, 1])
                if abs(u[0]) >= abs(u[1]):          # stable sign: long axis points +x (or +z)
                    u = u if u[0] > 0 else -u
                else:
                    u = u if u[1] > 0 else -u
                v = np.array([-u[1], u[0]])
                pu, pv = (pts - ctr) @ u, (pts - ctr) @ v
                length, depth = pu.max() - pu.min() + CELL, pv.max() - pv.min() + CELL
                if length < SEAT_LEN or not SEAT_DEPTH[0] <= depth <= SEAT_DEPTH[1]:
                    continue
                ctr = ctr + u * (pu.max() + pu.min()) / 2 + v * (pv.max() + pv.min()) / 2
                if not self.roofed(*ctr):
                    continue
                if not self.headroom(ctr, u, v, length, depth, float(np.median(top[ci[:, 0], ci[:, 1]]))):
                    continue
                owner = Counter(own[ci[:, 0], ci[:, 1]].tolist()).most_common(1)[0][0]
                found.append({"c": ctr, "u": u, "v": v, "len": float(length), "depth": float(depth),
                              "top": float(np.median(top[ci[:, 0], ci[:, 1]])), "part": self.parts[owner]})
        return found

    def front(self, b: dict) -> tuple[np.ndarray, str]:
        """Unit xz direction the bench faces, and a note when the guess is weak."""
        vert = np.abs(self.nrms[:, 1]) < 0.3
        cen = self.tris[vert].mean(axis=1)
        area = 0.5 * np.linalg.norm(np.cross(self.tris[vert][:, 1] - self.tris[vert][:, 0],
                                             self.tris[vert][:, 2] - self.tris[vert][:, 0]), axis=1)
        rel = cen[:, [0, 2]] - b["c"]
        du, dv = rel @ b["u"], rel @ b["v"]
        band = (np.abs(du) <= b["len"] / 2) & (cen[:, 1] > b["top"] + 0.1) & (cen[:, 1] < b["top"] + 1.5)
        side = {s: float(area[band & (s * dv > b["depth"] / 2 - 0.05) & (s * dv < b["depth"] / 2 + 0.7)].sum())
                for s in (1, -1)}
        wall = 0
        if max(side.values()) > 0.15 and max(side.values()) > 2 * min(side.values()):
            wall = -1 if side[1] > side[-1] else 1           # face away from the wall
        roof = 0
        if len(self.roof):
            rc = self.roof.reshape(-1, 3)[:, [0, 2]].mean(axis=0) - b["c"]
            off = float(rc @ b["v"])
            roof = (1 if off > 0 else -1) if abs(off) > 0.1 else 0
        s = wall or roof or 1
        strong = max(side.values()) > 4 * min(side.values()) + 0.5
        note = "" if wall and (strong or roof in (0, wall)) else \
            f"front guess weak (wall {wall:+d}, roof {roof:+d}, wall area +v {side[1]:.2f} / -v {side[-1]:.2f})"
        return b["v"] * s, note


# --------------------------------------------------------------------------------------------------------- layout
def yaw_of(f: np.ndarray) -> float:
    return round(math.degrees(math.atan2(-f[0], -f[1])), 1) + 0.0   # no -0.0


def spots(scene: Scene, benches: list[dict], avoid: list | None = None) -> tuple[list[dict], list[str]]:
    """Seats (centre outwards, round-robin over benches), then standing spots (ends, then in front; roofed first).
    `avoid`: base-game people (x, z) ours must keep MIN_GAP from; a seat slides along its bench to clear them."""
    notes, seats, stands = [], [], []
    base = np.array(avoid or [], float).reshape(-1, 2)

    def free(xz) -> bool:
        return not len(base) or bool((np.linalg.norm(base - xz, axis=1) >= MIN_GAP).all())
    for b in benches:
        f, note = scene.front(b)
        b["f"] = f
        if note:
            notes.append(f"{b['part']} bench at ({b['c'][0]:.2f}, {b['c'][1]:.2f}): {note}")
        n = max(1, int((b["len"] + 0.3) / SEAT_PITCH))      # end sitters 0.25 m in: <1.3 m: 1, 1.3-2.0 m: 2, 2.1-2.8 m: 3
        offs = sorted(((k - (n - 1) / 2) * SEAT_PITCH for k in range(n)), key=abs)
        lim = max(0.0, b["len"] / 2 - 0.25)
        taken: list[float] = []
        for o in offs:                                # slide off base-game people, else drop the seat
            tries = sorted((o + s * SEAT_SLIDE * k for k in range(int(2 * lim / SEAT_SLIDE) + 1) for s in (1, -1)),
                           key=lambda t: abs(t - o))
            ok = next((t for t in tries if -lim - 1e-6 <= t <= lim + 1e-6 and free(b["c"] + b["u"] * t)
                       and all(abs(t - q) >= SEAT_PITCH - 1e-6 for q in taken)), None)
            if ok is None:
                notes.append(f"{b['part']} bench: a seat dropped (base-game people)")
            else:
                taken.append(ok)
        seats.append([{"sit": True, "xz": b["c"] + b["u"] * o, "y": b["top"] - SIT_DROP, "f": f, "u": b["u"],
                       "part": b["part"]} for o in taken])
        ground = scene.ground(*(b["c"] + f * (b["depth"] / 2 + STAND_FRONT)))
        cands = [(b["c"] + b["u"] * s * (b["len"] / 2 + STAND_END + out), True)
                 for out in (0.0,) + STAND_OUT for s in (1, -1)]
        reach = b["len"] / 2 + STAND_ROW_EXTRA
        for row in STAND_ROWS:
            cands += [(b["c"] + f * (b["depth"] / 2 + row) + b["u"] * k * STAND_PITCH, False)
                      for k in range(-int(reach / STAND_PITCH), int(reach / STAND_PITCH) + 1)]
        for xz, end in cands:
            # free, and not hidden: nothing solid right in front of the spot (dev.2: a stander behind a side post)
            if scene.clear(*xz, ground) and all(scene.clear(*(xz + f * d), ground) for d in HIDE_CHECK):
                stands.append({"sit": False, "xz": xz, "y": ground, "f": f, "part": b["part"], "end": end,
                               "roof": scene.roofed(*xz), "d": float(np.linalg.norm(xz - b["c"]))})
    sitters = [s for b in seats for s in b]
    order = []
    while any(seats):
        for s in seats:
            if s:
                order.append(s.pop(0))

    def blocks(s):                                    # in front of a sitter: within SIT_CLEAR along the bench
        return any(-0.1 < (s["xz"] - t["xz"]) @ t["f"] < SIT_REACH and abs((s["xz"] - t["xz"]) @ t["u"]) < SIT_CLEAR
                   for t in sitters)

    def behind(s):                                    # behind a bench's back (outside the shelter's back wall)
        return any((s["xz"] - b["c"]) @ b["f"] < -b["depth"] / 2 - 0.1 for b in benches)

    def stacked(s):                                   # standing behind a base-game person (last choice)
        return any(-SIT_REACH < (s["xz"] - p) @ s["f"] < 0.1 and abs((s["xz"] - p) @ np.array([-s["f"][1], s["f"][0]]))
                   < SIT_CLEAR for p in base)

    stands = [s for s in stands if not blocks(s) and not behind(s) and free(s["xz"])]
    stands.sort(key=lambda s: (stacked(s), not s["roof"], s["roof"] and not s["end"], s["d"]))   # outside: nearest first
    for s in stands:                                  # keep people apart
        if all(np.linalg.norm(s["xz"] - o["xz"]) >= MIN_GAP for o in order):
            order.append(s)
    if any(not s["sit"] and not s["roof"] for s in order[:5]):
        notes.append("some standing people are outside the roof")
    if len(order) < 5:
        notes.append(f"only {len(order)} free spot(s) for 5 people")
    return order, notes


def people(order: list[dict]) -> list[dict]:
    out = []
    for cond, k in PLAN:
        if k >= len(order):
            continue
        s = order[k]
        g = "man" if k % 2 == 0 else "wom"
        out.append({"name": f"dds{k + 1}_{cond}", "hookup": f"mover_hookup.nbst_{g}_{'s' if s['sit'] else 'i'}{cond}",
                    "pos": [round(float(s["xz"][0]), 3), round(float(s["y"]), 3), round(float(s["xz"][1]), 3)],
                    "yaw": yaw_of(s["f"])})
    return out


# ----------------------------------------------------------------------------------------------------------- draw
def draw(path: pathlib.Path, title: str, scene: Scene, benches: list[dict], locs: list[dict], notes: list[str]):
    allt = scene.obst
    lo = allt.reshape(-1, 3).min(axis=0) - 1.2
    hi = allt.reshape(-1, 3).max(axis=0) + 1.2
    S = 90
    tw, th = int((hi[0] - lo[0]) * S), int((hi[2] - lo[2]) * S)
    fh = int((hi[1] - lo[1]) * S)
    W, H = max(tw, 700), th + fh + 60 + 16 * (len(notes) + 2)
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    top = lambda x, z: (int((x - lo[0]) * S), int(40 + (z - lo[2]) * S))
    front = lambda x, y: (int((x - lo[0]) * S), int(40 + th + 20 + (hi[1] - y) * S))
    d.text((6, 4), title, fill="black")
    d.text((6, 20), "top view (x right, z down; -z is up the page)   front view below (x, y)", fill="gray")
    for i in np.argsort(scene.ymax):                  # roof as outline only, so walls and seats show through
        if scene.ymin[i] <= ROOF_Y:
            t = scene.tris[i]
            c = (120, 120, 120) if abs(scene.nrms[i, 1]) < 0.3 else (215, 215, 200)
            d.polygon([top(p[0], p[2]) for p in t], fill=c, outline=(120, 120, 120))
    for t in scene.roof:
        d.polygon([top(p[0], p[2]) for p in t], outline=(150, 180, 230))
    addon = scene.obst[len(scene.tris):]
    for t in addon:
        d.polygon([top(p[0], p[2]) for p in t], outline=(230, 150, 60))
    for t in scene.tris:
        d.polygon([front(p[0], p[1]) for p in t], outline=(170, 170, 170))
    d.line([front(lo[0], 0), front(hi[0], 0)], fill=(0, 140, 0))
    for b in benches:
        corners = [b["c"] + b["u"] * su * b["len"] / 2 + b["v"] * sv * b["depth"] / 2 for su, sv in ((1, 1), (1, -1), (-1, -1), (-1, 1))]
        d.polygon([top(*c) for c in corners], outline=(200, 0, 0), width=3)
        d.line([front(b["c"][0] - b["len"] / 2, b["top"]), front(b["c"][0] + b["len"] / 2, b["top"])], fill=(200, 0, 0), width=3)
    spot: dict[tuple, list[dict]] = {}
    for l in locs:
        spot.setdefault((tuple(l["pos"]), l["yaw"]), []).append(l)
    for (pos, yaw), ls in spot.items():
        x, y, z = pos
        sit = ls[0]["hookup"].split("_")[-1][0] == "s"
        c = (0, 90, 220) if sit else (0, 160, 70)
        cx, cz = top(x, z)
        r = 9 if sit else 13
        d.ellipse([cx - r, cz - r, cx + r, cz + r], outline=c, width=3)
        a = math.radians(yaw)
        d.line([cx, cz, cx - math.sin(a) * 30, cz - math.cos(a) * 30], fill=c, width=2)
        label = ls[0]["name"].split("_")[0][3:] + " " + ls[0]["hookup"].split("_")[-2] + ": " + \
            " ".join(l["name"].split("_")[1] for l in ls)
        d.text((cx + r + 2, cz - 6), label, fill=c)
        px, py = front(x, y)
        d.ellipse([px - 4, py - 4, px + 4, py + 4], fill=c)
    yy = 40 + th + fh + 30
    d.text((6, yy), "blue small ring = sitting, green big ring = standing, line = facing; label = spot, man/wom, conditions"
                    " (ns all day dry, ds day dry, dr rainy day, nr rainy night). red = seat, orange = optional part",
           fill="black")
    for k, n in enumerate(notes):
        d.text((6, yy + 16 * (k + 1)), "! " + n, fill=(200, 0, 0))
    img.save(path)


# ----------------------------------------------------------------------------------------------------------- main
def draft(base: pathlib.Path, rel: str, out: pathlib.Path, reviewed_map: dict | None = None) -> dict:
    pm = Pmg(ref_path(base, rel).read_bytes(), rel)
    names = [p[0] for p in pm.parts]
    variants = pmd_variants(ref_path(base, rel[:-4] + ".pmd").read_bytes(), names)
    geo = part_triangles(pm)
    layouts = {}
    reviewed = (reviewed_map or {}).get(rel)
    if reviewed and set(reviewed) == set(variants):
        # keep the reviewed variant -> part map; draft each part once, clear of every variant that shares it
        groups: dict[str, list[str]] = {}
        for v, part in reviewed.items():
            groups.setdefault(part, []).append(v)
        runs = [(vs, sorted({p for v in vs for p in variants[v]})) for vs in groups.values()]
    else:
        runs = [([v], vis) for v, vis in variants.items()]
    for vnames, vis in runs:
        scene = Scene(geo, vis)
        benches = scene.benches()
        order, notes = spots(scene, benches, AVOID.get(rel.rsplit("/", 1)[1][:-4]))
        if not benches:
            notes.append("no seat found")
        locs = people(order)
        key = tuple((l["name"], l["hookup"], tuple(l["pos"]), l["yaw"]) for l in locs)
        if len(vnames) > 1:                          # a reviewed group: never merged with another
            key = (tuple(vnames), key)
        layouts.setdefault(key, {"variants": [], "locs": locs, "scene": scene, "benches": benches, "notes": notes})
        layouts[key]["variants"].extend(vnames)
    entry = {"fingerprint": pm.geometry_fingerprint(), "variants": {}, "parts": {}, "notes": []}
    stem = rel.rsplit("/", 1)[1][:-4]
    for k, lay in enumerate(layouts.values()):
        group = set(lay["variants"])
        fixed = (reviewed_map or {}).get(rel, {}).get(lay["variants"][0])
        if fixed and all((reviewed_map or {})[rel].get(v) == fixed for v in group):
            hosts = [fixed]
        else:
            hosts = [p for p in names if not collision(p) and not p.startswith("_")
                     and all(p in variants[v] for v in group) and not any(p in variants[v] for v in variants if v not in group)]
        bench_parts = {b["part"] for b in lay["benches"]}
        hosts.sort(key=lambda p: (p not in bench_parts, names.index(p)))
        tag = "+".join(lay["variants"])
        if not lay["locs"]:
            entry["notes"].append(f"{tag}: no people ({'; '.join(lay['notes'])})")
        elif not hosts:
            entry["notes"].append(f"{tag}: no part is visible in exactly these variants — place by hand")
        else:
            entry["parts"].setdefault(hosts[0], []).extend(lay["locs"])
            for v in lay["variants"]:
                entry["variants"][v] = hosts[0]
        entry["notes"] += [f"{tag}: {n}" for n in lay["notes"]]
        seats = ", ".join(f"{b['part']} {b['len']:.2f} x {b['depth']:.2f} m, top {b['top']:.2f} m" for b in lay["benches"])
        draw(out / f"{stem}__{k + 1}.png", f"{rel}  variants: {tag}  ->  part {hosts[0] if hosts else '?'}   seats: {seats or 'none'}",
             lay["scene"], lay["benches"], lay["locs"], lay["notes"])
    return entry


def render(doc: dict) -> str:
    """The layouts as YAML, one locator per line (the format of the committed file)."""
    flow = lambda v: yaml.safe_dump(v, default_flow_style=True, width=1000, sort_keys=False).strip()
    lines = ["models:"]
    for rel, e in doc.items():
        lines += [f"  {rel}:", f"    fingerprint: {e['fingerprint']}", f"    variants: {flow(e['variants'])}", "    parts:"]
        for part, locs in e["parts"].items():
            lines.append(f"      {part}:")
            lines += [f"        - {flow(l)}" for l in locs]
        lines.append(f"    notes: {flow(e['notes'])}" if not e["notes"] else "    notes:")
        lines += [f"      - {flow(n)}" for n in e["notes"]]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="*")
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--fresh", action="store_true", help="ignore the committed variant -> part map")
    args = ap.parse_args()
    mp = yaml.safe_load((ROOT / "megapack.yaml").read_text(encoding="utf-8"))
    base = base_ref_dir(reference_root(repo_game(ROOT)), mp["base_game"]["version"])
    out = args.out or output_dir(ROOT, "build").parent / "review" / "shelters"
    out.mkdir(parents=True, exist_ok=True)
    rels = [m if "/" in m else SHELTERS + m.removesuffix(".pmg") + ".pmg" for m in (args.models or PHASE1)]
    ref_fetch(base, rels + [r[:-4] + ".pmd" for r in rels])
    committed = yaml.safe_load(LAYOUTS.read_text(encoding="utf-8"))["models"] if LAYOUTS.is_file() else {}
    reviewed = {} if args.fresh else {k: v["variants"] for k, v in committed.items()}
    doc = {}
    for rel in rels:
        e = draft(base, rel, out, reviewed)
        doc[rel] = e
        n = sum(len(v) for v in e["parts"].values())
        print(f"{rel}: {n} locators on {sorted(e['parts'])}; {len(e['notes'])} note(s)")
        for note in e["notes"]:
            print("   ! " + note)
    (out / "bus_stop_layouts.draft.yaml").write_text(
        "# DRAFT from tools/draft_shelter_layouts.py — review against the PNGs next to it, then copy each model's\n"
        f"# entry into {LAYOUTS.relative_to(ROOT).as_posix()}\n" + render(doc), encoding="utf-8", newline="\n")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
