# Tri-coupled as a real process-bigraph Composite — design

**Goal:** Re-author the tri-coupled mechanics (and later divergence + particle-consensus)
as an actual process-bigraph **Composite** that bundles separate Processes + Steps sharing
stores, instead of one monolithic `TriCoupledProcess`. Then the spec viewer shows the real
structure with no special-casing, and `/run` executes the actual bigraph.

**Scope / order:** `tri_coupled` first (land + review), then `divergence_compare` and
`particle_consensus` on top of it in follow-ups.

**Equivalence bar:** *Faithful re-expression*, not bit-for-bit. Same coupling laws + wiring
(vertex→shape, munk→position, CPM→area, one-step lag), validated by the existing metrics
(`consensus_spread`, `n_cells`) and the overlay looking right. Small numeric drift from a
uniform one-step lag is acceptable.

## Current architecture (what we're replacing)

`mechanism/tri_coupled.py` — `TriCoupledProcess(Process)`, ~440 lines, one node. In
`__init__` it compiles the vertex + munk twins (`compile(bp, backend)` → mechanics
instances) and sets up a raw `viva_cpm` world. `update()` runs one lock-step coupling cycle
driven entirely from `self._prev` (last step's geometry):

1. **consensus** = weighted avg of the three twins' centroids (munk dominant) → `nudge`
   (munk) + `offsets` (= consensus − vertex position).
2. **rasterize** prev vertex footprints (shifted by `offsets`) → CPM target labels; blend
   into the CPM lattice; step the CPM world; relabel to stable ids; compute per-cell `cpm_area`.
3. step **vertex** with `target_size = prev cpm_area`; step **munk** with `nudge` + `target_size = cpm_area`.
4. emit geometry; `consensus_spread`, `n_cells`.

The "prev drives this step" structure is exactly a bigraph of Processes + Steps sharing
stores — so this decomposes with the grain.

## Target Composite

Reuses the existing mechanics port contract (`compile/base.py`): backends read
`INPUT_PORTS` (incl. `target_size`; munk also reads a `nudge` input) and write `OUTPUT_PORTS`
(incl. `positions`, `footprints`).

**Nodes (Processes):**
- `vertex` — `VertexBackend`. in: `target_size`. out: `positions`, `footprints`, `sizes`.
- `munk` — `MunkBackend`. in: `nudge`, `target_size`. out: `positions`.
- `cpm` — **new `CPMShapeFollowerProcess`** (extracted from `TriCoupledProcess`): the
  rasterize-from-vertex + blend + step + relabel + area logic. in: vertex `footprints` +
  `offsets`. out: `cpm_positions`, `cpm_area`, `cpm_labels`. This is the one genuinely
  bespoke twin (in tri-coupled, CPM shape is *driven by vertex*, not evolved standalone),
  so it is its own Process rather than a stock `CPMBackend`.

**Steps (pure, stores→stores):**
- `ConsensusStep` — in: the three `positions`. out: `consensus`, `nudge` (= consensus),
  `offsets` (= consensus − vertex position).
- `AreaStep` — in: `cpm_area`. out: `target_size` (map consumed by vertex + munk). (A single
  uniform one-step lag for both twins — the small drift this introduces for munk vs the
  current code is within the faithful-equivalence bar.)
- `RenderStep` (terminal) — in: all geometry. out: writes the overlay HTML (today done inside
  `update()`), gated by the `render` config as now.

**Stores:** per-twin geometry (`vertex/munk/cpm positions`, `footprints`), coupling
(`consensus`, `nudge`, `offsets`, `cpm_area`, `cpm_labels`, `target_size`), metrics
(`consensus_spread`, `n_cells`). The one-step lag is the stores holding last step's values
when the Steps run.

**Generator:** `composites/tri_coupled.py` returns a multi-node document (the nodes + steps +
stores above) instead of `{state: {tri_coupled: <one process>}}`. `solo` mode (used by
divergence) becomes: wire only one twin, no coupling steps.

## Task plan (tri_coupled only)

1. **`CPMShapeFollowerProcess`** — extract raster/blend/step/relabel/area from `TriCoupledProcess`
   into a Process with the ports above. Unit test: given a fixed vertex footprint set +
   offsets, it produces stable labels + a sane `cpm_area`.
2. **`ConsensusStep`** — the weighted-consensus + nudge + offsets math, as a Step. Unit test
   against hand-computed values (reuse `W_MUNK/W_VERTEX/W_CPM`).
3. **`AreaStep`** — cpm_area → target_size map. Trivial Step + test.
4. **`RenderStep`** — move `_write_overlay` into a terminal Step (keep the HTML identical).
5. **`tri_coupled` generator** → multi-node document wiring 1–4 + VertexBackend + MunkBackend,
   with `solo` wiring one twin. Keep `consensus_spread` / `n_cells` outputs.
6. **Validate** vs the current monolith on `tri_coupled_patch.yaml`: compare the
   `consensus_spread` trajectory (same shape, within tolerance) + eyeball the overlay; the
   spec viewer now shows the decomposed structure.
7. Retire / thin `TriCoupledProcess` once the composite is the generator's path (keep the
   extracted helpers it shares).

**Non-goals:** bit-exact reproduction; touching divergence/particle-consensus yet; changing
the blueprint schema or the mechanics backends' own contracts.
