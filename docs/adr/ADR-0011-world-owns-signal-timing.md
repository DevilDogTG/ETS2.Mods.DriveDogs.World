# ADR-0011: World owns signal timing: the 64 semaphore profiles move here from AI Traffic, unchanged

- Status: accepted
- Date: 2026-12-11
- Amends: [ADR-0006](ADR-0006-world-owns-traffic-lights.md) (scope: "the traffic lights" now includes their timing,
  not only the flash timing and the lenses)

## Context

- **The rule.** On 2026-12-11 the maintainer adopted "one game file, one owner" for the DriveDogs family. Each game
  file has exactly one DriveDogs owner. A mod higher in the load order replaces a lower mod's whole file, so when two
  mods ship the same file, one side's change is lost without any error. AI Traffic owns what spawns, moves or parks.
  World owns the static world, and that includes every traffic-light file: `def/world/semaphore_profile*` (timing) and
  `def/world/semaphore_model*` (models, flash, crossing sounds). The evidence is the cross-mod ownership audit
  (ETS2 row E-12).
- **Today the ETS2 timing is split between two mods.** DriveDogs AI Traffic Pack 1.8.0 edits the 64
  `tr_sem_prof.*` units of `def/world/semaphore_profile.sii` (`interval[]`, `cycle[]`, `sleep_time_*`). These are
  Real Traffic Density 1.60.a's timings (its ADR-0005, "Traffic lights take RTD's timings"). World edits the 108
  `tr_sem_mdl.*` units (ADR-0004/0006). In ATS, World already owns `semaphore_profile*`.
- **The values are settled.** The maintainer asked World to keep the current ETS2 decision rather than port ATS
  World's `tools/signal_timing.py`, whose shorter greens were tuned for US junctions.

## Decision

1. **World carries the 64 profiles unchanged** in `world/signals.yaml`, a hand-kept base-edit file in
   `base_edits.edits`. It is copied verbatim from AI Traffic Pack 1.8.0's `traffic/edits.yaml`, and the YAML loads
   equal to it. No tool generates it. A future timing change is made here.
2. **The move happens in order.** World ships the timing first (1.10.0). AI Traffic drops its copy in its next build
   after that and amends its ADR-0005. While both ship the file, the values are identical and AI Traffic loads above
   World, so nothing changes in game.

## Consequences

- World alone now gives RTD's signal timing. Before, it came only with AI Traffic loaded.
- After a game update, `megapack check` validates the edits against the new base like every other base edit. A new
  base profile gets no edit until one is added here. (The 1.62 `2ph`/`3ph` profiles already have theirs.)
- AI Traffic keeps Real Traffic Density as a reference for its density work. World does not follow RTD's timing
  updates automatically: the timing is World's own now.
