# Backend initial_state() + materialized composite view — design (small change)

**Status:** approved via scoping Q&A · **Date:** 2026-12-14 · **Repo:** viva-multicell-blueprint-sim
**Branch:** `feat/streamlined-actor-studio` (folded in — the studio surfacing needs its Compile stage)

## Intent & why

`Composite.initial_state()` returns empty top-level stores (`positions: {}`, `types: {}`,
`alive: {}`, …) because the mechanics backends inherit the base `Process.initial_state()`
(`return {}`) — they only materialize those stores on their first `update()`. The placed
cells live in `<backend>.config.initial_state` and are read from there (config is the
backend's input channel), so nothing is lost — but a freshly-built composite document shows
empty stores, which reads as "my initial state is missing."

Process-bigraph already calls **each edge's `initial_state()` at Composite construction** and
merges the result into the stores the document left at type defaults (the "#200" machinery in
`composite.py`). So giving the backend a faithful `initial_state()` makes a constructed
Composite show the cohort without a run.

## Implementation note (what shipped vs. this plan)

Two findings narrowed the plan during the build:
1. **Seeding `types`/`alive` breaks runs.** `RulesProcess` keys its cohort off `types`
   (`cids = [c for c in types if alive[c]]`), so a seeded cohort makes rules fire at
   `global_time=0` before `FieldProcess` has produced `field_grid` → a field-referencing
   rate_expr raises `unknown field`. **So `initial_state()` seeds only geometry —
   `positions` + `sizes`** — which leaves every downstream process inert at t=0 (unchanged
   runs). Full `types`/footprint materialization needs the field layer seeded too (deferred).
2. **Studio surfacing uses a config-derived summary, not `/spec` materialize.** Constructing a
   Composite per spec view is costly and would only show the partial (geometry) seed. Instead
   the Compile view renders a **cohort summary + caption** parsed client-side from the
   document's `config.initial_state` (the complete placement, types included) — cheaper, and
   complete. The `/spec` route is unchanged (import-light preserved).

## Scope (confirmed)

- **Visibility, not a contract change.** The cohort's source of truth stays
  `config.initial_state`; this only *seeds the top-level stores from it* so the JSON shows the
  cohort. (We are NOT making the backend read its cohort from the shared stores as input —
  that larger "editable JSON initial state" change was considered and deferred.)
- **Universal fields first.** Seed the physics-free, backend-independent ports derivable
  directly from the cell list; defer backend-specific footprints (CPM voxels / Vertex polygons)
  to a later pass — they're built on the first step anyway.
- **Also surface in the studio** so the Compile-stage JSON shows the seeded stores.

## Design

### Framework — `compile/base.py`

Add to `MechanicsBackend` (the base both CPM/Vertex/Munk subclass):

```python
def initial_state(self):
    """Seed the backend's output stores from config.initial_state so a constructed
    Composite shows the placed cohort before any step. Physics-free fields only:
    positions (centroids), sizes, types, alive. Footprints/neighbors/shared_surface
    require the backend's physics and are left for the first update()."""
    cells = self.config.get("initial_state", []) or []
    positions, sizes, types, alive = {}, {}, {}, {}
    for c in cells:
        cid = str(c.get("id"))
        if cid in ("", "None"): continue
        if c.get("centroid") is not None: positions[cid] = [float(x) for x in c["centroid"]]
        if c.get("size") is not None: sizes[cid] = float(c["size"])
        if c.get("type") is not None: types[cid] = str(c["type"])
        alive[cid] = True
    out = {}
    if positions: out["positions"] = positions
    if sizes: out["sizes"] = sizes
    if types: out["types"] = types
    if alive: out["alive"] = alive
    return out
```

- Keys are `str(cell id)` to match the backend's `sorted_cell_ids` / output-map keying.
- These ports are all `overwrite[...]`, so the first `update()` still atomically replaces them
  — **runs are unaffected** (seeding only changes the *pre-run* view; the first step overwrites
  with the physics-materialized values, which for positions may differ slightly from the raw
  input centroids — that is honest: the seed shows where cells were placed).
- In **tri-coupled**, each backend's `positions`/… port wires to its own namespaced store
  (`cpm_positions` / `vertex_positions` / `munk_positions`), so the three edges' `initial_state()`
  seed different stores and `combine()` sees no conflict.

### Studio — `plugin.py` `/spec` + `blueprint_studio.html`

- **`/spec` gains an opt-in `materialize` flag** (default off → unchanged behavior). When set,
  after building the document the handler constructs `Composite(document, core)` and returns the
  **serialized constructed state** (stores now seeded) in place of the raw document. Kept inside
  the handler (import-light contract preserved). On construction failure it falls back to the raw
  document with a diagnostic, never a 500.
- **The Compile stage** (`_specCurrent` / `_specFetch`) passes `materialize: true`, so the
  composite JSON shows the seeded top-level stores. Plus a one-line caption: *"Initial cells are
  materialized into the top-level stores here (seeded from each backend's `config.initial_state`);
  they are replaced by physics on the first step."*
- The per-run saved-run spec (`_specForRun`) stays raw (reproduces the exact executed document).

## Tests

- **Backend unit** (`tests/test_backend_initial_state.py`): `MechanicsBackend.initial_state()`
  (via a concrete backend) returns `positions`/`sizes`/`types`/`alive` keyed by `str(id)` from a
  known `config.initial_state`; empty/no-id cells skipped; empty config → `{}`.
- **Composite materialization**: constructing `blueprint_pipeline` (cpm) → `comp.state` has
  `positions`/`types` populated (N cells) **without a run** (today it's empty); a `run(1)` still
  succeeds and yields the same cell count.
- **Tri-coupled**: constructs without a `combine()` conflict and all three `*_positions` seed.
- **Run-equivalence**: a short run's recorded outputs are unchanged by the seeding (overwrite).
- **`/spec` materialize**: `materialize:true` returns a document whose top-level `positions` is
  non-empty for a fixture; `materialize` absent → unchanged raw document; import-light preserved.
- **Studio static**: the Compile stage wires `materialize` and shows the caption.

## What's left / deferred

- Backend-specific footprints (CPM occupancy / Vertex polygons / Munk discs) in `initial_state()`.
- The larger "backend reads cohort from the shared stores as input" (editable-JSON-initial-state)
  contract change.
- `n_cells` / consensus stores (owned by the tri-coupled merge step, not the backends) — out of
  scope for "universal fields".
