# ADR-0010: World puts people at the base game's roadside shelters, from reviewed per-model layouts

- Status: accepted
- Date: 2026-12-05

## Context

- **The wish.** Since 1.1.0 (ADR-0003), Busy Bus Stations' people wait only at the few bus-stop models it covers.
  The game's roadside shelters, over 2,000 placements on the 1.62 map, stay empty.
- **Where people can go.** A mover hookup placed as a locator in a model shows people wherever the model is placed.
  A locator only shows while its part is visible, so each variant needs its people on a part that is visible in
  exactly that variant. Placing people per map placement would mean editing map sectors, which World does not do.
- **Coverage.** The 11 most common shelter models are 1,081 of the 2,098 shelter placements on 1.62 (phase 1).
- **What the in-game tests showed** (1.9.0-dev.1 to dev.5, 2026-12-01 to 12-05):
  - sitters 0.6 m apart overlap; a seated person needs about 0.8 m;
  - a person standing in front of a sitter hides them;
  - a standing spot past the bench end can be hidden behind a side post;
  - an ad panel's bottom frame can look like a bench to a height scan;
  - the base game places its own people at some shelters, as Mover items or static figure models: 172 of the 1,081
    placements, and at 99 one is within 0.6 m of one of ours. A model-level layout cannot avoid them all, as the
    base game mostly seats them at the bench middle;
  - map flag `0x10` on a placement turns its movers off (79 of the 1,081 placements);
  - 36 placements sit on a bus-job passenger stop (type-37 item), where waiting passengers can appear too.

## Decision

1. **`tools/draft_shelter_layouts.py` drafts the layouts from the base geometry.** It finds benches (flat, seat
   height, at least 0.9 m long and 0.2–0.8 m deep, under the roof, with room to sit above), seats people 0.8 m apart
   (end sitters 0.25 m in), and adds standing spots on the bench line past the ends, then in front. It keeps:
   - any two people 0.8 m apart;
   - nobody within 1.5 m in front of a sitter (0.75 m to either side) or behind the back wall;
   - nothing solid 0.35 and 0.7 m in front of a standing spot.
   It writes review PNGs per layout.
2. **People per shelter:** 5 by dry day, 2 by dry night, 3 in daytime rain, 1 on a rainy night, with the `nbst_*`
   hookups in `world/units/unit/hookup/mover_hookup.nbst.sii`. Fewer when the shelter has no clear spot.
3. **The maintainer reviews the layouts in game; the reviewed ones are data.** `world/bus_stop_layouts.yaml` holds
   each model's geometry fingerprint, its variant -> part map and its locators. `tools/bus_stop_people.py` adds them to
   the base models in `overrides/` and fails when a model's geometry or variants changed since review.
4. **Base-game people are accepted, except where the maintainer asks otherwise.** Overlaps with them stay at the
   other 10 models. For `bus_stop_01_tr_blke` (static figures sat on our seat and stood in front of our stander at
   Edirne), the drafter's `AVOID` list holds every base-game person at that model's placements: ours keep 0.8 m from
   each, a seat slides along the bench or is dropped, and standing behind one is a last choice. That model has 1
   sitter and 4 people by dry day.
5. **Map-side cases are not fixed:** flag-`0x10` placements stay empty, and bus-job passengers may join ours.

## Consequences

- About half of the map's shelters have people, with one archive file per model and no map edits.
- A game update that changes one of the 11 models fails the build until it is drafted and reviewed again.
- Phase 2 (the other 50 shelter models, bus bays and terminals) uses the same drafter and review.
- Night and rain counts and FPS in dense cities were not checked in game before 1.9.0; they are follow-ups.
