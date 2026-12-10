# Actor-centric blueprint authoring — design

**Status:** draft for approval · **Date:** 2026-12-09 · **Repo:** viva-multicell-blueprint-sim
**Feature branch:** `feat/actor-centric-authoring`

## Intent & why

Blueprint Studio today edits a **process-centric** blueprint: a cell type's definition
is smeared across `cell_types`, `adhesion`, `rules`, `fields`, `immune`, `subcellular`.
That is the shape the simulators need, but it is a poor shape for *authoring* and for
*reuse* — you cannot pick up "a macrophage" and drop it into another model, because the
macrophage does not exist as one object anywhere.

This feature adds an **actor-centric** authoring layer on top: you describe each actor
(a cell type) by its **capabilities** — verbs like *chemotaxis / secretes / kills /
becomes / recruited / adheres* — build actors from **templates**, save them to and pull
them from an **actor library (DB)** for reuse, and press **Compile** to regroup the set
of actors down into the existing process-centric blueprint YAML that runs on the
simulators unchanged.

The win is authoring ergonomics and **actor reuse**: one macrophage, defined once,
reusable across models.

## Goals

- An **Actors** section in Blueprint Studio, **above** the existing Structured/YAML
  model view.
- An **actor** = a cell type described by: identity (`size`, optional `mobile`/mechanics)
  + an **adhesion profile** + a list of **capabilities** (verb + params).
- The capability vocabulary (confirmed grain): **adheres, chemotaxis, secretes, consumes,
  kills, becomes (transition), recruited** — each with its own parameters. Extensible: a
  new capability is a new entry in the mapping table + one compile function.
- **Templates** — starter actors (e.g. phagocyte, epithelium, cytotoxic-lymphocyte)
  shipped with the plugin.
- An **actor library (DB)** — save actors to / load actors from a store, for reuse across
  the blueprints in the workspace.
- A **Compile** button that regroups the actors into the process-centric blueprint YAML,
  **merging** the compiled biology into the environment the model view owns.
- The actor→blueprint mapping lives in **one tested home** in the sim package
  (Approach 2), surfaced to the UI via plugin API routes.
- **`recruited` fires end-to-end** (requester's choice "pull recruitment in now"): Compile
  scaffolds the whole recruitment stack — `immune.types`, a pre-placed latent pool, and a
  `systemic_ode` — so a recruited actor actually recruits. This is the one capability that
  reaches into the environment; see "Recruitment (pulled in)" below for its cost and the
  lineage constraint it inherits from the engine.

## Non-goals (this phase = "A now")

- **No reverse lift (YAML → actors).** Opening an existing blueprint (e.g. Sego) shows it
  in the model view as today; it does **not** auto-populate actor cards. That round-trip
  is **Phase B**, explicitly later.
- **No cross-repo/global library yet.** The actor file format is designed to be portable
  so promotion to a shared library is a change of *location* + a registry, not a reformat
  — but this phase stores actors **workspace-local**.
- **General placement stays in the model view.** "How many of each actor, where"
  (`initial_state`) is not in the actor section this phase. The actor section
  defines/assembles actor *types*. **Exception:** a `recruited` actor's *latent pool* is
  placed by Compile (a narrow, recruitment-specific `extra_blocks` slice), because the pool
  is what the engine activates — see "Recruitment (pulled in)".
- **Environment stays in the model view**, with the recruitment exception above. `domain`,
  field *definitions* (`D`, `decay`, `dynamics`), general `initial_state`, and the mechanics
  engine are owned by the model view; Compile preserves them. The one thing Compile may
  *add* to the environment is a `systemic_ode` when a `recruited` actor needs one and the
  model view has none (a shipped default, overridable, flagged by a diagnostic).

## Anti-goals (failure even if it "works")

- The actor→blueprint mapping drifts from the real blueprint schema, or is untested, so
  Compile can silently emit invalid/misleading blueprints.
- Compiled blueprints fail `blueprint/schema.validate()` or don't run through the existing
  `compile/to_{cpm,munk,vertex}` adapters.
- Compile **overwrites** environment the user set in the model view (e.g. wipes a field's
  `D`/`decay` when adding a chemotaxis entry).
- The actor format bakes in workspace-specific assumptions, making Phase B (cross-repo)
  a reformat rather than a move.

## Constraints

- **Plugin import-light contract** (load-bearing): `plugin.py` must import only stdlib /
  fastapi / `vivarium_workbench.plugins` at module scope. The actor compiler lives under
  the heavy `viva_multicell_blueprint` package, so routes **lazy-import** it inside the
  handler (load stays light; first compile pays a one-time import).
- Compiled output must satisfy `viva_multicell_blueprint/blueprint/schema.py` (`validate`)
  and the canonical contract (backend/run params stay out of the canonical biology).
- The blueprint YAML format the simulators consume **does not change**.
- Writing actor files to the workspace needs a workbench plugin **filesystem-write
  capability/accessor** (which one is a builder/plan detail; saving does **not** prompt —
  terse UX — it writes directly to `workspace/actors/`).
- **Recruitment vocab is closed** (engine constraint): `_counts_node` hardwires
  `macrophage_inflow→M`, `nk_inflow→K`, `cd8_inflow→E`, and `_ode_node` raises without a
  `systemic_ode.params` block. `recruited` actors map to those three lineages unless the
  model supplies a custom ODE + `systemic_ode.coupling.count_map`.

## Approaches considered

1. **Client-side (JS only).** Actor cards + DB + compile all in `blueprint_studio.html`
   JS. Fastest, instant preview. Rejected: the actor→blueprint mapping — the heart of the
   feature — would live only in JS, untestable in the sim suite and free to drift from the
   schema.
2. **Sim-canonical compiler (CHOSEN).** Actor schema + `actors_to_blueprint()` live in the
   sim package, pytest-covered; the plugin exposes `/actors` + `/compile` routes
   (lazy-import); the studio UI calls them. One tested home for the mapping; portable
   format for Phase B; same honest-by-construction shape as the Spec Propagation Map.
   Trade-off: Compile is a server round-trip (fine for a button) + one-time import cost.
3. **Hybrid.** Sim-canonical compiler for tests + a mirrored JS compiler for instant
   preview, reconciled by a fixture test. Best UX, but the mapping is written twice
   (drift/maintenance). Rejected for now; Compile is an explicit button, so instant
   preview isn't worth the duplication.

**Chosen: Approach 2**, confirmed with the requester.

## Design

### Data model — the Actor (`viva_multicell_blueprint/actors/model.py`)

An actor is a portable, self-contained object (one YAML file in the library):

```yaml
# actor file (library + templates share this format)
actor: macrophage            # id (stable; used for reuse)
label: Macrophage            # display name
template: phagocyte          # optional provenance (which template it came from)
type_name: M                 # the cell_types[].name it compiles to in a model
size: 25                     # -> cell_types[].target_size
mobile: true                 # optional -> cell_types[].mobile
adhesion:                    # this actor's adhesion profile (see shorthand below)
  medium: 10
  self: 25
  default: 20                # to any type not named
  NK: 10
  CD8: 10
capabilities:
  - { verb: chemotaxis, field: virus, strength: 5000 }
  - { verb: recruited,  lineage: macrophage }          # macrophage | nk | cd8 (engine-closed)
  - { verb: kills,      target: I, rate_expr: "k_kill" } # self (M) is the killer; I is the victim
  - { verb: secretes,   field: ifn, rate: 1.0 }
```

- `adhesion` shorthand keys: `self` (same type), `medium` (empty space), `default`
  (any unnamed type), or an explicit `type_name`. The compiler expands these against the
  model's full type set.
- **Field references** (`chemotaxis.field`, `secretes.field`, `consumes.field`) are the
  actor's **ports onto the environment**: the named field must exist in the model's
  `fields` (owned by the model view). Compile validates the reference and warns on a
  dangling field. This port concept is what makes actors portable for Phase B.

### The capability → blueprint mapping (`actors/compile.py`)

One pure function per verb; `actors_to_blueprint(actors, environment)` folds them:

| verb | params | emits |
|---|---|---|
| (identity) | `size`, `mobile` | `cell_types[] {name:type_name, target_size:size, mobile?}` |
| `adheres`/`adhesion` | profile | `adhesion[] {a:self, b:other, strength}` (expanded, de-duped) |
| `chemotaxis` | `field`, `strength` | `fields[field].chemotaxis += {type, strength}` |
| `secretes` | `field`, `rate` | `fields[field].secretion += {type, rate}` |
| `consumes` | `field`, `rate` | `fields[field].uptake += {type, rate}` |
| `kills` | `target`, `rate_expr`, `to?` | `rules += {type:kill, killer:<self type_name>, target, to:(to or "D"), rate_expr}` — **self is the killer** (so the kill is contact-gated by the engine), `target` is the victim type, `to` the fate (default `D`) |
| `becomes` | `to`, `rate_expr` | `rules += {type:transition, from:type_name, to, rate_expr}` |
| `recruited` | `lineage` (macrophage\|nk\|cd8) | the full recruitment stack — see below |

- **Compile is a MERGE, not an overwrite.** `actors_to_blueprint` takes the *current
  blueprint* (from the model view) as `environment`, keeps `domain` / field *definitions*
  (`D`/`decay`/`dynamics`) / `initial_state` / mechanics engine, and **replaces the
  actor-owned content**: `cell_types`, `adhesion`, `rules`, `immune`, and the per-type
  lists *inside* each field (`chemotaxis`/`secretion`/`uptake`) — while preserving each
  field's definition. Compiling the same actors twice is idempotent.
- Output is validated with `blueprint.schema.validate()` before return; errors surface in
  the UI, not a silent bad blueprint.
- **One-way (A-now).** Actors are the source for the biology sections. Hand-editing those
  sections in the YAML view is a divergence that the next Compile overwrites (Phase B adds
  reconciliation). The UI warns about this.

### Recruitment (pulled in — the `recruited` capability)

Per the requester's choice, `recruited` fires end-to-end rather than just declaring intent.
A `recruited` actor compiles the **whole** recruitment stack, because the engine needs all
three pieces (see `compile/_shared.py`):

1. **`immune.types[<lineage>_inflow] = type_name`** — the driver→active-type map the
   `ImmuneRecruitmentProcess` reads. `lineage` ∈ {macrophage, nk, cd8} maps to the engine's
   hardwired count keys M / K / E.
2. **A latent pool in `initial_state.extra_blocks`** — pre-placed cells at the tissue margin
   that the engine *activates* on recruitment (the `activations` port). Compile adds a
   default pool per recruited actor (size/margin overridable in the model view). Exact
   latent-type naming + activation convention: the builder confirms against a constructed
   recruiting fixture (there is no in-repo Sego to copy — see Tests).
3. **A `systemic_ode`** — `_ode_node` *raises* without a `params` block. Compile ships a
   **default `price_ode` params template**; if the model view already has a `systemic_ode`
   it is kept, otherwise the default is injected and a **diagnostic** records that Compile
   supplied it. The ODE is model-level, not per-actor; this is the one environment object
   Compile may add.

**Constraint & diagnostics.** Recruitable actors are limited to the macrophage/nk/cd8
lineages the registered `price_ode` drives. A `recruited` actor with any other lineage, or a
model that supplies its own ODE without a matching `count_map`, gets a diagnostic (not a
silent no-op). `local_fraction` from the old mapping is **dropped** — the engine consumes it
nowhere.

**Sizing note.** `recruited` is by far the heaviest capability (it alone touches
`initial_state` and `systemic_ode`). It is gated behind the recruiting golden test below; if
planning shows the ODE-scaffolding is too large for this phase, it can be split out without
affecting the other capabilities.

### My calls from the builder check (settled, flagged for review)

- **`kills` ownership** — the actor holding `kills` is the **killer** (`killer=<self>`),
  `target` is the victim, `to` defaults to `D`. This makes the kill contact-gated, matching
  the engine's `kill {killer, target, to}` shape (`mechanism/rules.py`).
- **Fate-state actors** — types that are only *reached* (e.g. `I` infected, `D` dead) are
  **minimal actor cards** (identity only: `type_name` + `size`, no capabilities). "Actor =
  any cell type"; a `becomes`/`kills` target must resolve to some card, minimal is fine.
- **Adhesion conflicts** — adhesion is symmetric; if two actors' profiles disagree on a pair
  (M says M–H=20, H says H–M=15), Compile raises a **diagnostic** (surfaced in the UI), it
  does **not** silently pick one or throw a raw `ValueError` (the lowering in
  `compile/adhesion.py` would otherwise crash on unequal reversed duplicates).
- **Actor-types ↔ placement check** — Compile replaces `cell_types` from the actors but
  preserves `initial_state`; if the preserved placement references a type no actor provides,
  Compile emits a diagnostic (a mismatch would otherwise build cells with no type tag).
- **Document shape** — Compile emits **flat_v1** YAML (the canonical shape
  `Blueprint.from_dict` normalizes to). A sectioned_v2 model view is normalized to flat on
  Compile, noted in the UI.
- **Save UX** — saving to the library writes directly to `workspace/actors/` with no confirm
  prompt (terse UX).

### Library / templates (`actors/library.py` + `actors/templates/`)

- **Templates** ship in the package: `viva_multicell_blueprint/actors/templates/*.yaml`
  (phagocyte, epithelium, cytotoxic-lymphocyte, … — final set is a builder call).
- **Workspace library**: actors saved by the user live at `workspace/actors/*.yaml`
  (git-tracked, portable format). `library.list()` returns templates + workspace actors;
  `library.load(id)`, `library.save(actor)`.
- Portability for Phase B: because an actor file is self-contained and references fields
  only by name (ports), moving the file to a shared/global location is all Phase B's
  cross-repo library needs on the storage side.

### Plugin routes (extend the existing `blueprint-studio` plugin, `plugin.py`)

Added to `BlueprintStudioPlugin` (kept import-light; handlers lazy-import `actors`):

- `GET  /api/plugins/blueprint-studio/actors` → `{templates:[…], library:[…]}`
- `GET  /api/plugins/blueprint-studio/actors/{id}` → one actor
- `POST /api/plugins/blueprint-studio/actors/{id}` → save to `workspace/actors/` (needs
  the FS-write capability, O1)
- `POST /api/plugins/blueprint-studio/compile` → body `{actors:[…], environment:<current
  blueprint>}` → `{yaml, diagnostics:[…]}`

New capabilities declared only as needed; `/compile` is read-only (no capability beyond
plugin load); `/actors` save needs workspace-write. `ai_excluded` as appropriate.

### UI (`blueprint_studio_static/blueprint_studio.html`)

A new **Actors** panel above the Structured/YAML tabs:

```
┌ Actors ─────────────────────────────────────────────  [+ from template ▾] [⤓ from library ▾] ┐
│  ┌ Macrophage (M)  [phagocyte]        ★ save  ⋯ ┐   ┌ Epithelium (H)   ★ save  ⋯ ┐          │
│  │ size 25   adhesion: medium 10 · H 20 · …    │   │ size 25  adhesion: …        │          │
│  │ capabilities                                │   │ capabilities                │   [+ actor]│
│  │  • chemotaxis → virus (5000)        [edit]  │   │  • becomes I (infection)    │          │
│  │  • kills I on contact               [edit]  │   │  • …                        │          │
│  │  • recruited (macrophage lineage)  [+ cap ▾]│   │                             │          │
│  └─────────────────────────────────────────────┘   └─────────────────────────────┘          │
│                                                            [ Compile ↓ to model format ]      │
└───────────────────────────────────────────────────────────────────────────────────────────┘
   (below, unchanged) Structured view ⇄ Raw YAML   ·   Mechanics engine   ·   Run
```

- **+ from template**: instantiate a template as a new actor card.
- **⤓ from library**: browse saved actors (this workspace) and pull one in — the reuse path.
- **★ save**: write the card back to the library.
- **+ cap**: add a capability (verb picker → param form).
- **Compile ↓**: POST the cards + current blueprint to `/compile`, drop the returned YAML
  into the existing `#bp` box; Structured/YAML views re-render; diagnostics shown inline.
- Placement/engine/run below are unchanged.

### Tests (`tests/test_actors_compile.py`, `tests/test_actor_library.py`, plugin test)

- Capability unit tests: each verb emits the right section/shape (incl. `kills` → `killer=self`).
- `actors_to_blueprint` integration: a small actor set compiles to a blueprint that
  **passes `schema.validate()`**; idempotent on re-compile; merge preserves environment
  (field `D`/`decay`, `domain`, `initial_state` untouched); adhesion conflict + actor/
  placement mismatch each surface a diagnostic rather than crashing.
- A **golden** test — **self-contained, in-repo** (the canonical Sego blueprint is *not* in
  this repo; `composites/sego.py` loads it from an external workspace). The builder authors
  a small Sego-like actor set (an epithelial lineage H→I→D, a phagocyte M, lymphocytes NK/
  CD8) *in the test*, compiles it, and asserts the result validates **and** its mechanics
  node builds via the existing backend contract — i.e. the compiled biology is real, not
  just schema-shaped.
- A **recruiting** end-to-end test: a `recruited` actor compiles a blueprint whose
  `immune` + latent pool + injected `systemic_ode` let the immune node build and the
  activation path wire (confirms the pulled-in recruitment stack actually fires).
- Library round-trip: save→load is identity; templates load + validate.
- Plugin contract: import-light; routes exist; `/compile` returns valid YAML for a fixture.

## What's left to the builder

- Exact capability param forms + the verb-picker UX details.
- The starter template set (names + contents).
- Whether `kills`/`becomes` `rate_expr` is free-text (matches schema `rate_expr: string`)
  or a small guided builder — free-text is the minimum and schema-valid.
- Visual polish of the actor cards (follows the Studio's existing style).

## Open questions

None outstanding. The builder check's one requester-decision — how far `recruited` reaches —
was answered "pull recruitment in now" and is specified in "Recruitment (pulled in)" above.
All other builder-check findings are settled as my calls ("My calls from the builder check").
The actor-DB-write capability (former O1) is a plan-level wiring detail (terse, no-confirm,
writes `workspace/actors/`).
