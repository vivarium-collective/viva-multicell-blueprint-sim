# Streamlined actor studio — a linear actors → composite(JSON) → run → results flow

**Status:** draft for approval (revised after builder check) · **Date:** 2026-12-14 · **Repo:** viva-multicell-blueprint-sim
**Feature branch:** `feat/streamlined-actor-studio`
**Builds on:** [`2026-12-09-actor-centric-blueprint-authoring-design.md`](./2026-12-09-actor-centric-blueprint-authoring-design.md) (the actor model + `actors_to_blueprint`) and the existing `/spec` composite-document route (the process-bigraph JSON this reorganizes around).

## What the builder check changed (read this first)

The first draft of this design assumed the executable **composite JSON was never exposed**
and proposed a new `compile/seam.py`, a `/compile-composite` route, and a refactor of
`blueprint_pipeline`. A builder check against the current tree found that **wrong**:

- `POST /api/plugins/blueprint-studio/spec` (`plugin.py:66-114`) already builds the
  process-bigraph composite **document** — via the *same* `@composite_generator` the run
  path uses, without running — and returns `{composite, document}`. The "JSON shown == the
  document the run executes" invariant is therefore already structurally guaranteed.
- The SPA already renders that document as monospace JSON with **Copy** and **Download .json**
  (`blueprint_studio.html:1155-1210`), surfaced both for the current engine and per saved
  run, and it covers **every** engine (cpm/vertex/munk/tri/divergence) via `jobFor` — not
  just the three backends `compile(blueprint, backend)` knows.
- `/spec` is already tested (`tests/test_blueprint_studio_plugin.py:138-173`).

So the composite-JSON capability exists. The proposed seam/route/refactor would be redundant
and would even **regress** tri/divergence (which don't go through `compile(blueprint, backend)`).
This revision **drops all of that backend work** and rescopes the feature to what is actually
missing: **a legible linear spine, and JSON views at the two stages that lack them.**

## Intent & why

Blueprint Studio has all the parts — a template picker, actor cards, a structured/YAML model
view, an initial-state canvas, engine tiles, a Run button, a saved-runs list, and a
composite-document (`/spec`) JSON viewer — but they sit side by side without a spine, so the
natural path *create an actor → put it in a simulation → set its initial state → compile to
the executable composite → run → results* is not legible in the UI, and JSON "truth" is only
available for the final composite, not for the actor or the assembled simulation.

This feature reorganizes the studio into that **single linear flow** and **fills in the two
missing JSON views** (per-actor, and the assembled blueprint), reusing the existing `/spec`
composite viewer as the Compile stage's artifact. Nothing about the compile *engine* changes;
the existing `compile(blueprint, backend)` inside `blueprint_pipeline` already **is** the
translation seam a future compile-by-rewrite swap would replace, and `/spec` would show the
new composite automatically — so "staged for compile-by-rewrite" is satisfied by the existing
architecture, documented here, with no new code.

The win: a legible end-to-end path from a reusable actor to a running simulation, with the
real JSON artifact inspectable at every stage.

## Goals

- **A linear five-stage spine** (stepper/accordion) replacing the current ad-hoc layout,
  reusing every existing control:
  1. **Actors** — templates/library + capability cards (unchanged mechanics) · **+ per-actor
     JSON view (new).**
  2. **Assemble** — which actors are in this sim; environment (`domain`, fields); the
     initial-state canvas (place cells, set counts). ("Add to simulation" + "set initial
     state".) The existing **Compile ↓** (`/compile`) produces the assembled blueprint ·
     **+ assembled-blueprint JSON view (new).**
  3. **Compile** — engine (cpm/vertex/munk/tri/divergence) + subcellular selectors, and the
     **existing `/spec` composite viewer relocated/reframed here** as "Compile → executable
     process-bigraph composite", showing the composite JSON (Copy/Download, already built).
  4. **Run** — run N steps (existing async path, unchanged).
  5. **Results** — spatial video / metrics / downloads / saved runs (existing), each saved
     run keeping its per-run `/spec` JSON (already present).
- **JSON at every stage, read-only (inspect/copy/download):** actor JSON and assembled-
  blueprint JSON are **new**; the composite JSON already exists and is reused; the per-run
  composite JSON already exists. All four use **one reusable JSON-panel component** factored
  out of the existing `_specRender`/`_specCopy`/`_specDownload` (`blueprint_studio.html:1166-1185`).
- **Reuse, don't rebuild, the composite path.** Stage 3 is the existing `/spec` route +
  viewer, reframed — no new route, no `compile/seam.py`, no `blueprint_pipeline` change.
- **Document the compile-by-rewrite swap point.** A short note (design + a code comment at
  the `compile()` call in `blueprint_pipeline`) identifying `compile(blueprint, backend)` /
  the composite generators as the seam a future elaborate∘dissolve implementation replaces,
  with `/spec` surfacing the result unchanged. No code beyond the comment.

## Non-goals (this phase)

- **No new backend route, seam module, or run-path refactor.** `/spec` + `/compile` +
  `compile()` already provide actors→blueprint→composite; the composite JSON is already
  exposed. (Reversal of the first draft, per the builder check.)
- **No compile-by-rewrite wiring.** Documented as the existing seam; swapping it is a later,
  isolated change that needs no UI work.
- **No JSON as the editable/persisted format.** JSON views are read-only (inspect/copy/
  download); YAML stays the authoring + on-disk format. (Requester-confirmed.)
- **No change to the actor model, capability vocab, `actors_to_blueprint`, `/spec`,
  `/compile`, `/run`, templates, library, backends, or the run/results plumbing.** This is a
  UI reorganization + two new read-only JSON views built on data already on the client.
- **No rewrite of the SPA.** `blueprint_studio.html` is reorganized in place; `panel.js` /
  `plugin.json` / the iframe host wiring are untouched.

## Anti-goals (failure even if it "works")

- The reorganization **drops or breaks a working control** — template picker, actor cards,
  structured/YAML editors, the initial-state canvas, engine/subcellular tiles (incl. tri and
  divergence), the `/spec` viewer, Run, or saved-runs management.
- A **new, parallel composite-JSON path** is introduced that can diverge from `/spec` (the
  thing the first draft would have done) — stage 3 must be the existing `/spec` viewer, so
  the displayed composite stays the document the run executes.
- The new actor / blueprint JSON views **misrepresent** the data — e.g. an actor JSON that
  doesn't match what `/compile` / `save` send, or a blueprint JSON that isn't the current
  edited blueprint. They must serialize the *same* client state those routes use.
- The spine **hides** power features behind the linear flow such that an experienced user
  can no longer reach the structured editors, multi-engine selection, or raw YAML.

## Constraints

- **Plugin import-light contract** (load-bearing, tested `test_blueprint_studio_plugin.py`):
  unchanged — this phase adds **no** routes, so `plugin.py`'s imports don't change.
- The two new JSON views are **client-side only**: actor JSON from the card's own state
  (the same object `/compile` and `save` post — `blueprint_studio.html:1476,1451`), blueprint
  JSON via `js-yaml.load(<#bp textarea>)` → `JSON.stringify`. No server round-trip, no new
  endpoint.
- The composite ("spec") JSON stays sourced from `/spec` exactly as today.
- YAML remains the on-disk + editable format; JSON is display-only (`json`/`JSON.stringify`),
  never persisted.
- The studio's capability set stays `registry:run` + `runs.db:read` (unchanged).

## Approaches considered

1. **Build a new seam + `/compile-composite` route + run-path refactor (first draft).**
   Rejected after the builder check: redundant with `/spec`, and regresses tri/divergence
   (which bypass `compile(blueprint, backend)`).
2. **Reorganize the UI around the existing capabilities; add only the two missing JSON views
   (CHOSEN).** Smallest honest change that delivers the requested streamlined flow and
   per-stage JSON. The composite path (the hard part) is reused unchanged; the compile-by-
   rewrite "staging" is already structural (the `compile()` seam) and only documented.
3. **Reorganize UI + proactively refactor `compile()` into a named seam now for the future
   swap.** Deferred: the swap isn't in this phase, `compile()` is already a single call site
   in `blueprint_pipeline`, and a premature rename churns a tested path for no present gain. A
   code comment marks the seam instead.

**Chosen: Approach 2**, following the builder check and the requester's "both, staged" +
"inspect/copy/download" choices (the "staged" is realized by the existing seam, not new code).

## Design

### The five-stage spine — `blueprint_studio_static/blueprint_studio.html` (reorganize in place)

Reorganize the existing SPA into five sections (a stepper or numbered accordion — builder's
choice of widget), each reusing the controls that already exist, each with a **`⟨view JSON⟩`**
affordance where relevant:

```
① Actors    [+ from template ▾] [⤓ from library ▾]   actor cards (edit capabilities)
            each card: … ★ save   ⟨JSON⟩                                    ← NEW view
② Assemble  which actors are in this sim · environment (domain/fields) ·
            initial-state canvas (place cells, set counts) · [Compile ↓ → blueprint]
            ⟨blueprint JSON⟩ (beside the existing raw-YAML)                 ← NEW view
③ Compile   engine [cpm│vertex│munk│tri│divergence] · subcellular [none│ode│…]
            [ Compile → executable composite ]  ⟨composite JSON⟩            ← EXISTING /spec viewer, reframed
④ Run       steps [__]  [ Run ]   status …
⑤ Results   spatial video · metrics · downloads · saved runs (each ⟨Spec⟩) ← EXISTING
```

- **Stage 1 (Actors):** the existing actors panel (`#actors-panel`), mechanics unchanged.
  Each card gains a `⟨JSON⟩` toggle rendering the card's actor object (the same shape posted
  at `blueprint_studio.html:1476`/`:1451`) through the reusable JSON panel.
- **Stage 2 (Assemble):** the existing **Compile ↓** (`/compile`, actors+env→blueprint YAML),
  the structured/raw-YAML views, and the initial-state canvas. A **blueprint `⟨JSON⟩`** mirror
  renders `js-yaml.load(#bp)` as JSON next to the editable YAML (YAML stays the editor; JSON
  is the read-only mirror).
- **Stage 3 (Compile):** move the engine tiles + subcellular selector here, and **relocate
  the existing "⬓ Process-bigraph spec" button + viewer** (`blueprint_studio.html:275`,
  `:1155-1210`) here, relabeled "Compile → executable composite" / "process-bigraph composite
  (what runs)". Its behavior is unchanged: `POST /spec` with the current engine's
  `job.composite`+overrides → render `document` as JSON (Copy/Download). Covers all engines
  via the existing `jobFor` (`:929-955`).
- **Stage 4 (Run):** the existing `startRun` path, unchanged — it runs the same engine stage
  3 showed, so the composite JSON shown is the document the run builds.
- **Stage 5 (Results):** the existing results surfacing + saved-runs list, each saved run
  keeping its per-run `⬓ Spec` JSON (`:1130`). No change beyond living in the spine.

### The reusable JSON panel — factor out of `_specRender`

Factor the existing `_specRender`/`_specCopy`/`_specDownload` (`blueprint_studio.html:1166-1185`)
into one small component `jsonPanel(hostEl, obj, {filename})` that renders `JSON.stringify(obj, null, 2)`
in a monospace block with **Copy** + **Download .json**. The existing spec viewer, the new
actor view, and the new blueprint view all call it — one JSON-rendering path, consistent copy/
download, no duplication. (This is the only shared-code change; it's a pure refactor of
existing display code with the same behavior.)

### Compile-by-rewrite swap point (documentation only)

Add a short "Swap point" note to this design and a one-line comment at the `compile(bp, …)`
call in `composites/pipeline.py:blueprint_pipeline` (`pipeline.py:43-44`): this call (and the
`@composite_generator`s behind `jobFor`) is the blueprint→composite translation a future
compile-by-rewrite (elaborate∘dissolve) implementation would replace; `/spec` and the stage-3
viewer surface whatever composite it produces, so no UI change is needed for that swap. No
code change beyond the comment.

### My calls (settled; flagged for review)

- **Reuse `/spec`, add no backend.** Stage 3 is the existing route+viewer reframed; the first
  draft's seam/route/refactor are dropped. (Direct consequence of the builder check.)
- **Reorganize, don't rewrite**; all current controls survive, relocated into stages; the
  structured editors, multi-engine tiles, and raw YAML stay reachable within the spine.
- **JSON is a read-only mirror** everywhere (one `jsonPanel` component); YAML stays the
  editor/persist format. (Requester-confirmed.)
- **Simulation = the assembled blueprint**, reframed in the UI; no new persisted object.
  (Requester-confirmed.)
- **Relocate (not duplicate) the spec viewer** into stage 3; the per-run spec in stage 5
  stays where it is.
- **Compile-by-rewrite staging = documentation**, since `compile()` is already the single
  seam; no premature refactor.

### Tests

- **UI static** (extend `tests/test_actors_studio_ui.py`): `blueprint_studio.html` contains
  the five-stage markers, a per-actor `⟨JSON⟩` affordance, the blueprint-JSON mirror, and the
  relocated spec viewer wiring (`/spec` + `jsonPanel`), matching the existing static-assertion
  style.
- **Reusable panel** (small static or jsdom check, builder's call): `jsonPanel` renders
  JSON + Copy + Download, and the three callers (actor, blueprint, spec) use it.
- **No new backend tests** — no routes added. The existing `test_blueprint_studio_plugin.py`
  (`/spec`, import-light) and `test_actors_plugin.py` (`/compile`, `/lift`, `/actors`) must
  still pass unchanged.
- Existing `test_actors_compile.py`, `test_actors_reverse.py`, `test_studio_video.py`,
  `test_actor_library.py` continue to pass (untouched paths).

## What's left to the builder

- Stepper vs numbered-accordion widget for the spine, and whether stages collapse.
- The `jsonPanel` markup/styling (follows the existing spec-viewer look) and where the
  per-stage `⟨JSON⟩` toggles sit on each card/section.
- Whether stage-2's blueprint JSON mirror sits beside the raw-YAML box or inside a shared
  `⟨JSON⟩` toggle (one reusable panel preferred).
- Exact relabeling copy for the relocated spec viewer ("Compile → executable composite" vs.
  "process-bigraph composite (what runs)").
- Keeping the experienced-user escape hatches (raw YAML, multi-engine, structured editors)
  visible within the spine rather than buried.

## Open questions

1. **Stage 5 results JSON.** Saved runs already expose per-run composite JSON (`⬓ Spec`). Do
   you also want a run **results** summary JSON (status/label/paths from the Simulations DB,
   and/or final metrics)? Out of scope as written (the per-run spec + existing result links
   are the honest surface); a fuller results JSON is a separable follow-on — flag if you want
   it in this phase.
2. **Spec viewer: relocate vs. also-keep.** Default is to relocate the "⬓ Process-bigraph
   spec" button into stage 3. If you'd rather keep it next to Run *and* add the stage-3 view,
   say so (minor).
