# Fields as first-class actors — Foundation design

**Status:** draft for approval · **Date:** 2026-12-20 · **Repo:** viva-multicell-blueprint-sim
**Feature branch:** `feat/field-actors`

> Piece 1 of 3 in a program. The other two (Studio integration; the actor-library-atlas
> didactic figures for studies 0–3) are brainstormed and built separately, after this.
> Both depend on this Foundation.

## Intent & why

Today a diffusible **field** (`virus`, `ifn`, `chemokine`, `il10`) is **environment-owned**:
its PDE parameters (`D`, `decay`, `dynamics.dt`, `dynamics.substeps`) live in the blueprint's
`fields:` list and are *preserved* by `actors_to_blueprint` — never authored. You cannot pick
up "the IFN field" as an object, edit its diffusion, or drop it into another model the way you
can a cell actor. Cells are first-class actors; fields are not.

This Foundation makes a field a **first-class actor** (decision **F2**, confirmed with the
requester): a field-actor carries capability **verbs** — `diffuses{D}` and `decays{rate}` (plus
the integration params `dt`, `substeps`) — mirroring how cell-actors carry `secretes`/`kills`/…
So the actor model, the compile path, and (downstream) the Studio's one actor list + capability
editor are **uniform across cells and fields**, and the full executable process bigraph is
authored end-to-end from actors.

This unblocks the two downstream pieces: the Studio can let you *add a field* and compile the
full connected bigraph, and the didactic figures can render "fields → PDEs → hooked into cells"
off real compiler output.

## Goals

- **Field-actor = a first-class `Actor`** with a `kind: field` discriminator and capability
  verbs `diffuses{D, dt, substeps}` + `decays{rate}`. (`kind: cell` is the default → every
  existing actor/template is unchanged.)
- **`actors_to_blueprint` authors the `fields:` PDE params** from field-actors, where today it
  only preserved them. Cell field-verbs (`secretes`/`consumes`/`chemotaxis`) still attach the
  per-type `secretion`/`uptake`/`chemotaxis` lists onto those same field entries — unchanged.
- **`blueprint_to_actors` round-trips fields** — one field-actor per `fields:` entry, verbs read
  back from `d`/`decay`/`dynamics`.
- **Field-actor templates shipped**: `virus`, `ifn`, `chemokine`, `il10`, with the real atlas/Sego
  PDE params, alongside the existing cell templates.
- **One thin seam, `actors_to_composite(actors, environment, backend)`** = `actors_to_blueprint`
  then the existing `compile(blueprint, backend)` → the full executable process-bigraph document.
  This is the single home both downstream pieces call to get "the full correct process bigraph."
- **Diagnostics, not crashes**: a cell capability that names a field with no field-actor *and* no
  env field → error diagnostic; an authored field whose `substeps*dt ≠ 1` or whose `D` fails the
  diffusion stability bound → a compile-time diagnostic (today `FieldProcess._check_stability`
  raises only at runtime).
- **pytest coverage**: field-actor round-trip, compile-to-blueprint golden, stability diagnostics,
  and a compile-to-composite smoke (reuses `compile()`), in the sim suite.

## Non-goals

- **No Studio UI changes** — no `panel.js` / `blueprint_studio.html` edits. That is Piece 2.
- **No figures** — Piece 3.
- **No change to `FieldProcess` or `compile()` internals** — they already assemble and wire the
  field PDEs; this piece only *authors* their inputs and exposes the seam.
- **Cell↔field coupling ownership is unchanged** — `secretes`/`consumes`/`chemotaxis` and their
  per-type rates stay on the **cell** actors; field-actors do **not** own the wiring. (We keep
  F2's uniformity without F3's roundtrip inversion.)
- **No new mechanics** — diffusion/decay semantics are exactly today's FieldProcess.

## Anti-goals (failure even if it "works")

- Field-actor output drifts from the `fields:` shape `FieldProcess` consumes
  (`{name, d, decay, dynamics:{dt,substeps}, secretion, uptake, chemotaxis}`), so an authored
  field runs wrong or not at all.
- A field authored through the actor layer fails `_check_stability` **at runtime** with no prior
  diagnostic (the thing this piece is supposed to catch at compile).
- **Back-compat break**: an existing blueprint (Sego) whose fields live in the environment, with
  no field-actors, stops compiling or loses its field params. Field-actors must be *additive* —
  an env field with no field-actor is still preserved exactly as today.
- Compile silently overwrites a field's per-type `secretion`/`uptake`/`chemotaxis` (authored by
  cells) when a field-actor re-authors that field's PDE params.

## Constraints

- **Plugin import-light contract** (load-bearing, from the actor-centric design): `plugin.py`
  imports only stdlib / fastapi / `vivarium_workbench.plugins` at module scope. `actors_to_composite`
  pulls in the heavy `compile()`/engine stack, so it must be **lazy-imported inside the seam**, and
  any future route calling it lazy-imports as the existing `/compile` route does.
- Compiled output must still pass `blueprint/schema.validate()` and run through `compile()`.
- The blueprint `fields:` YAML format **does not change**.
- This **revises a prior boundary**: the 2026-12-09 actor-centric design made field *definitions*
  "owned by the model view, preserved by Compile." We deliberately move field *definitions* into
  the actor layer. Env-defined fields remain fully supported (preserved) for back-compat; a
  field-actor is the authoring path, not a new requirement.
- The `Actor` dataclass today encodes cell semantics (`type_name`→`cell_types[].name`,
  `size`→`target_size`, `adhesion`). A field-actor reuses `actor`/`label`/`type_name` (as the
  field *name*) and leaves `size`/`adhesion`/`mobile` unused.

## Approaches considered (field-actor model shape, within F2)

1. **One `Actor` class with a `kind` discriminator (CHOSEN).** Add `kind: "cell" | "field"`
   (default `"cell"`). A field-actor sets `kind: "field"`, uses `type_name` as the field name,
   and carries `diffuses`/`decays` capabilities. One class, one library list, one capability
   editor downstream — the uniformity F2 is for. Compile/reverse branch on `kind`.
2. **A separate `FieldActor` sibling dataclass.** Cleaner static typing, but two shapes in the
   actor list, two code paths through compile/reverse, and it breaks "one actor editor" in the
   Studio. Rejected — it defeats F2's point.

**Chosen: Approach 1.**

## Design

### Data model — `viva_multicell_blueprint/actors/model.py`

Add a `kind` discriminator to `Actor` (default `"cell"`, so every existing file/template is
unchanged). A field-actor is one portable YAML, same library format as cells:

```yaml
# actor file — a field-actor
actor: virus                 # id (stable, used for reuse)
kind: field                  # NEW; default "cell" when absent
type_name: virus             # the field name cells reference as field['virus']
label: Virus
capabilities:
- verb: diffuses
  D: 0.17882616694562153
  dt: 0.2
  substeps: 5
- verb: decays
  rate: 0.00028612186711299444
```

- `kind` defaults to `"cell"` in `from_dict`/`to_dict`; `to_dict` omits it when `"cell"` (no churn
  to existing cell actors/templates).
- For a field-actor, `type_name` **is the field name**. `size`/`adhesion`/`mobile` are unused and
  not emitted.
- Verbs: `diffuses` carries `D`, `dt`, `substeps` (diffusion + its integration step — they set
  stability together); `decays` carries `rate`. (Rationale for the split: `dt`/`substeps` go with
  `diffuses` because the stability bound is diffusion-vs-step; `decays` is a separate verb so the
  figure and editor show decay as its own capability.)

### Compile — `viva_multicell_blueprint/actors/compile.py`

- A new `_FIELD_ACTOR_VERBS = {"diffuses", "decays"}` and a `_field_actor(actor, bp_fields, diags)`
  builder that writes/updates the `fields:` entry for `actor.type_name`:
  `{"name": name, "d": D, "decay": rate, "dynamics": {"dt": dt, "substeps": substeps}}`.
- In `actors_to_blueprint`: **partition** actors into cells and fields up front.
  1. Seed `fields` from the environment (as today), then **apply field-actors** (author/override
     the PDE params for their field). An env field with no field-actor is preserved unchanged.
  2. Build `cell_types`/`adhesion`/`rules` from cell-actors (today's path), with cell field-verbs
     (`secretes`/`consumes`/`chemotaxis`) attaching per-type lists onto the (now possibly
     actor-authored) field entries.
  3. A cell field-verb naming a field that is neither an env field nor a field-actor → **error**
     diagnostic (today it already errors on "unknown field"; the set it checks against now includes
     field-actors).
- **Stability diagnostics**: after assembling each field, run the existing `_check_stability` logic
  (lifted to return diagnostics rather than raise) → `error`/`warning` entries. This moves the
  runtime `ValueError` to a compile-time diagnostic without changing `FieldProcess`.

### Reverse lift — `viva_multicell_blueprint/actors/reverse.py`

`blueprint_to_actors` emits, in addition to the cell-actors it already lifts, **one field-actor per
`bp["fields"]` entry**: `kind: field`, `type_name = name`, `diffuses{D=d, dt, substeps}` +
`decays{rate=decay}`. The per-type `secretion`/`uptake`/`chemotaxis` lists continue to lift onto the
**cell** actors' capabilities exactly as today (coupling stays on cells).

### The compile-to-composite seam — `viva_multicell_blueprint/actors/compile.py`

```python
def actors_to_composite(actors, environment=None, backend="cpm", options=None):
    """actors -> blueprint -> the full executable process-bigraph composite document.
    Reuses the existing compile(); heavy imports are lazy (import-light contract)."""
    result = actors_to_blueprint(actors, environment)
    from ..compile import compile as _compile          # lazy: engine stack
    from ..blueprint.canonical import to_canonical      # if compile() wants a canonical bp
    composite = _compile(to_canonical(result.blueprint), backend=backend, options=options)
    return composite, result.diagnostics
```

(Exact canonicalization call is a builder detail — match whatever `compile()` expects; `sego.py`'s
`_load_blueprint`/`compile()` path is the reference.)

### Templates — `viva_multicell_blueprint/actors/templates/`

Ship `virus.yaml`, `ifn.yaml`, `chemokine.yaml`, `il10.yaml` with the real params from the atlas /
Sego blueprints (e.g. virus `D≈0.1788`, `decay≈2.86e-4`, `dt=0.2`, `substeps=5`). `list_actors()`
groups them with the existing cell templates (a `kind` field lets the Studio later section them).

### Tests — `tests/`

- `test_field_actors_roundtrip`: blueprint with fields → `blueprint_to_actors` → `actors_to_blueprint`
  reproduces the `fields:` PDE params and the per-type coupling lists.
- `test_field_actors_compile`: field-actor + cell-actor set → blueprint golden (field authored).
- `test_field_actors_stability`: an unstable authored field → a stability **diagnostic** (no raise).
- `test_field_actors_back_compat`: Sego env fields with **no** field-actors → unchanged blueprint.
- `test_actors_to_composite`: the seam returns a runnable composite (1-step smoke via `compile()`).

## What's left to the builder

- Exact canonicalization inside `actors_to_composite` (match `compile()` / `sego.py`).
- Whether `_check_stability` is refactored in place to emit diagnostics or wrapped (behavior must
  stay identical for `FieldProcess`'s runtime path).
- Template param values: sourced from the committed atlas/Sego blueprints, not invented.
- Minor: `list_actors()` summary shape may gain `kind` for the Studio; harmless here, used in Piece 2.
```
