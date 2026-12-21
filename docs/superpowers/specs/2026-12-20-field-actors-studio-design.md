# Field-actors in Blueprint Studio — design (Piece 2)

**Status:** draft for approval · **Date:** 2026-12-20 · **Repo:** viva-multicell-blueprint-sim
**Feature branch:** `feat/field-actors-studio` (stacked on `feat/field-actors`, Piece 1)

> Piece 2 of 3. Depends on Piece 1 (field-actors Foundation, PR #19). Piece 3 (the
> actor-library-atlas didactic figures) is separate and later.

## Intent & why

Piece 1 made a field a first-class actor (`kind: field`, `diffuses`/`decays` verbs) and
taught the compiler to author fields from field-actors. But the Blueprint Studio still only
lets you author **cells** in its Stage-1 Actors panel; fields are editable only as raw YAML in
the Stage-2 model view. This piece surfaces field-actors in the Studio so you **add a field
from a template and edit its PDE params** right next to the cells, and Compile produces the
full connected process bigraph from one actor surface.

Ownership (decided: **B — both editable**): a field stays editable in **both** places — as a
field-actor card in Stage 1 *and* as the Fields card in Stage 2's model-view YAML — reconciled
by Compile.

## Goals

- A labeled **Fields** subsection inside the Stage-1 Actors panel, separate from the **Cells**
  list (decided: sectioned, not a mixed list).
- **Field-actor cards**: display + edit `diffuses{D, dt, substeps}` and `decays{rate}`; no
  size / adhesion / cell-verb affordances. A read-only **"coupled by"** line listing the cells
  that `secretes`/`consumes`/`chemotaxis` this field (derived from the cell roster).
- The actor **picker** offers field templates (`virus`/`ifn`/`chemokine`/`il10`) under a
  **Fields** group; **+ Add** adds a field-actor card.
- The capability vocabulary gains `diffuses`/`decays` (shown only on field cards, with
  help/examples); cell verbs unchanged.
- An **"authors `<name>`" badge** on a field-actor card whose name matches a field already in
  the Stage-2 YAML, so the Compile override (field-actor wins) is visible, not silent.
- **Field rename / delete cascade**: renaming a field-actor updates every cell `field=<name>`
  reference and the env field name (mirrors the existing cell-type rename cascade); deleting
  one drops/flags the cell field-verbs that referenced it.
- **Backend tweak**: `list_actors` summaries include `kind` so the picker can group cell vs
  field templates.
- Stability + other diagnostics already surface in the actor-diags area (Compile returns them);
  verify they render for field-actors.

## Reconciliation rule (the heart of "both editable")

- Stage 2 YAML (`#bp`) is the environment of record. A field with **no** field-actor is
  preserved exactly (Piece 1 back-compat).
- A field **with** a field-actor: the field-actor authors its PDE params at Compile (overrides
  the env field) — Piece 1's existing behavior. Cell↔field coupling stays authored on the cell
  cards and flows into the field regardless.
- Stage 1 cards ↔ Stage 2 YAML stay in sync through the existing **Compile ↓** (Stage 1 →
  `#bp`) and **Lift** (`#bp` → Stage 1) round-trip — the same model cells already use. No new
  reconciliation code in the Python compiler.

## Non-goals

- **No change to the Python compiler / reconciliation semantics** (Piece 1) beyond the
  `_summary` `kind` tag. `/compile`, `/lift`, `/actors`, `/run` routes unchanged.
- **No new compile route**; Stage 3's "Compile → executable composite" is unchanged — it
  already builds the full bigraph from `#bp`, and field-actors reach it through Compile ↓.
- **No removal of Stage-2 field editing** (both stay editable — decision B).
- **No cell↔field coupling authored on field cards** — `secretes`/`consumes`/`chemotaxis` stay
  on the cell cards.
- No cross-repo/global library, no new simulator wiring, no Stage-3 changes.

## Anti-goals (failure even if it "works")

- Field cards rendered with cell affordances (size / adhesion / cell verbs) that don't apply.
- **Silent override**: editing a field in Stage 2, then Compile wiping it with a stale
  field-actor value, with no visible "authors" indication.
- The picker listing a field template as a cell → **+ Add** creating a bogus `cell_type`.
- The JS verb vocabulary drifting from the Python compiler's verbs — `diffuses`/`decays` in
  `CAP_SCHEMA` must match Piece 1's `_FIELD_ACTOR_VERBS`.
- A field rename leaving dangling `field=<old>` references in cell capabilities.

## Constraints

- **Single-file, self-contained front-end**: `blueprint_studio_static/blueprint_studio.html`
  (js-yaml from CDN). Keep it self-contained; no build step.
- **Field-actor shape (Piece 1)**: `{actor, kind:"field", type_name:<fieldname>, label?,
  capabilities:[{verb:"diffuses", D, dt, substeps}, {verb:"decays", rate}]}`.
- `renderActors` currently assumes cell semantics (type_name→cell type, size, adhesion) — it
  must branch on `a.kind`.
- Plugin import-light contract unchanged (this piece doesn't touch `plugin.py`'s imports).

## Approaches considered

**UI structure** — decided in brainstorming: a **sectioned Fields subsection** within the
Stage-1 Actors panel (chosen) vs. a mixed cell/field list (rejected: inconsistent card types
side by side). Within "sectioned", the card rendering is **one `renderActors` that branches on
`kind`** and emits two labeled groups — rather than a separate render path — so the roster,
open-state, add/remove, and diagnostics stay one code path.

## Design

### Backend — `viva_multicell_blueprint/actors/library.py`

`_summary(d, source)` gains `"kind": d.get("kind", "cell")`. `list_actors()` structure is
otherwise unchanged (`templates` + `library` lists). This is the only backend change.

### Front-end — `blueprint_studio_static/blueprint_studio.html`

- **Verb vocabulary**: add `FIELD_VERBS = ["diffuses", "decays"]` and `CAP_SCHEMA` entries for
  each (what they do, params `D`/`dt`/`substeps` and `rate`, an example). The capability-verb
  picker in a card offers `FIELD_VERBS` when `a.kind==="field"`, else the existing cell verbs.
- **`renderActors`**: partition `actors` into cells and fields; render a **Cells** group then a
  **Fields** group, each with its own count. A field card shows: the field name (editable),
  its `diffuses`/`decays` params (editable number inputs bound to the caps), a read-only
  **"coupled by: M (secretes), NK (chemotaxis)…"** line scanned from the cell roster's
  `field=<thisname>` verbs, and an **"authors `<name>`"** badge when `#bp` already defines a
  field of that name. No size/adhesion controls.
- **Picker / `actorFetchCatalog`**: group the catalog by `kind` into `<optgroup label="Cells">`
  / `<optgroup label="Fields">` (needs the backend `kind`). **`actorAdd`** loads the chosen
  template via `/actors/{id}` (returns the full field-actor) and pushes a card — unchanged
  mechanism, now kind-aware.
- **Rename/delete cascade**: extend `renameActorType`/`removeActorRefs` (and
  `renameInBlueprint`) so a **field** rename updates every cell capability's `field` param and
  the env field's `name`/per-type lists; a field delete flags (diagnostic) or drops cell
  field-verbs that named it. Add `field`-ref awareness alongside the existing `TYPE_REF_PARAMS`
  (a new `FIELD_REF := caps where param "field" names a field`).
- **Compile / Lift**: the `/compile` POST already sends `actors` (incl. field-actors) and the
  `/lift` response already includes them (Piece 1) — no change to those calls. On load, lifted
  field-actors populate the Fields subsection.
- **Diagnostics**: unchanged path — Compile's diagnostics (incl. Piece 1 stability) render in
  `#actor-diags`. Verify a field stability error shows.

### Tests

- Backend: `tests/test_actors_plugin.py` (or a new `test_field_actors_studio.py`) asserts
  `list_actors()` summaries carry `kind`, and the field templates appear with `kind=="field"`.
- Front-end: this repo tests the Studio JS via `tests/test_actors_studio_ui.py` /
  `test_blueprint_studio.py` (DOM/string-level). Add coverage that the Fields subsection
  renders field cards, the picker groups by kind, and a field rename rewrites a cell's
  `field=` reference. (Exact harness: match the existing studio-UI test style.)

## What's left to the builder

- Exact card HTML/CSS reusing the existing `.actor-card` classes; the "coupled by" scan helper.
- Whether a field **delete** drops the referencing cell field-verbs or only warns — recommend
  **warn + leave** (mirrors how the compiler diagnoses unknown fields), builder's final call.
- The studio-UI test harness shape — follow `tests/test_actors_studio_ui.py`.
- Copy for the `diffuses`/`decays` help text and the "authors" badge wording.
