# Field-actors Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make a diffusible field a first-class actor — a `kind: field` `Actor` carrying `diffuses`/`decays` capability verbs — so the actor→blueprint→process-bigraph path authors fields end-to-end, in the sim package only.

**Architecture:** Extend the existing actor layer (`actors/model.py`, `compile.py`, `reverse.py`). A `kind` discriminator on `Actor`; field-actors author the blueprint's `fields:` PDE params where today they were only preserved; cell↔field coupling stays on the cells; one `actors_to_composite` seam chains the existing `actors_to_blueprint` + `compile()`. Reuse `FieldProcess` and `compile()` unchanged.

**Tech Stack:** Python 3.12, dataclasses, PyYAML, pytest. Existing `viva_multicell_blueprint` sim package.

**Spec:** `docs/superpowers/specs/2026-12-20-field-actors-foundation-design.md`

## Global Constraints

- **Back-compat is a hard rule:** an env-defined field with **no** field-actor must compile to an unchanged blueprint. Field-actors are purely additive.
- **Blueprint `fields:` schema does not change:** each entry is `{name, D, decay, dynamics: {dt, substeps}, secretion?, uptake?, chemotaxis?}` — keys exactly as in `workspace/blueprints/atlas_1_epithelium.yaml` (uppercase `D`).
- **`kind` defaults to `"cell"`:** `Actor.to_dict()` omits `kind` when `"cell"` so existing actor files, templates, and golden fixtures do not churn.
- **Cell↔field coupling ownership unchanged:** `secretes`/`consumes`/`chemotaxis` and their per-type rates stay on cell-actors; field-actors never own coupling.
- **Plugin import-light contract:** `actors_to_composite` lazy-imports the engine stack (`..compile`) inside the function body; nothing new is imported at `actors` package scope beyond stdlib/yaml.
- **No changes** to `FieldProcess`, `compile()`, `blueprint/schema.py`, or any `plugin.py`/UI file.

## Review Focus

- **Field-actor overrides an env field of the same name** → the actor's PDE params win; the field's per-type `secretion`/`uptake`/`chemotaxis` (from cells) are preserved. (Task 2)
- **A cell `secretes`/`consumes`/`chemotaxis` names a field that exists only as a field-actor (not in env)** → the per-type list attaches to the actor-authored field entry, no "unknown field" error. (Task 2)
- **Authored field with `substeps*dt ≠ 1` or `D` over the stability bound** → a compile-time diagnostic, not a runtime raise. (Task 3)
- **Two field-actors with the same `type_name`** → one duplicate-field `error` diagnostic, last-wins, no crash. (Task 2)
- **`to_dict()` on a plain cell actor** → byte-identical to today (no `kind` key), so `test_actors_golden` stays green. (Task 1)

---

### Task 1: `kind` discriminator on `Actor`

**Files:**
- Modify: `viva_multicell_blueprint/actors/model.py`
- Test: `tests/test_field_actors_model.py`

**Interfaces:**
- Produces: `Actor.kind: str` (default `"cell"`); `Actor.from_dict` reads `kind` (absent → `"cell"`); `Actor.to_dict` emits `kind` only when `!= "cell"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_kind_defaults_to_cell():
    a = Actor.from_dict({"actor": "m", "type_name": "M", "size": 25})
    assert a.kind == "cell"

def test_field_actor_roundtrips_kind():
    d = {"actor": "virus", "kind": "field", "type_name": "virus", "label": "Virus",
         "capabilities": [{"verb": "diffuses", "D": 0.1, "dt": 0.2, "substeps": 5},
                          {"verb": "decays", "rate": 0.001}]}
    assert Actor.from_dict(d).to_dict() == d

def test_cell_to_dict_omits_kind():
    a = Actor.from_dict({"actor": "m", "type_name": "M", "size": 25})
    assert "kind" not in a.to_dict()
```

- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_field_actors_model.py -v` → FAIL (`kind` unknown).
- [ ] **Step 3: Implement** — add `kind: str = "cell"` to the `Actor` dataclass; `from_dict` sets `kind=d.get("kind", "cell")`; `to_dict` inserts `"kind"` immediately after `"actor"` only when `self.kind != "cell"`.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_model.py -v` → PASS.
- [ ] **Step 5: Run the existing suite** — `pytest tests/test_actors_model.py tests/test_actors_golden.py -q` → PASS (no churn).
- [ ] **Step 6: Commit** — `git commit -m "feat(field-actors): add kind discriminator to Actor"`

---

### Task 2: Field-actors author the blueprint `fields:`

**Files:**
- Modify: `viva_multicell_blueprint/actors/compile.py`
- Test: `tests/test_field_actors_compile.py`

**Interfaces:**
- Consumes: `Actor.kind` (Task 1).
- Produces: module const `_FIELD_ACTOR_VERBS = {"diffuses", "decays"}`; helper `_field_actor(actor: Actor, fields: dict, diags: list) -> None` that sets `fields[actor.type_name]` PDE params; `actors_to_blueprint` partitions on `kind`.

- [ ] **Step 1: Write the failing tests**

```python
def test_field_actor_authors_pde_params():
    virus = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5},
                         {"verb": "decays", "rate": 2.9e-4}]})
    bp = actors_to_blueprint([virus], {}).blueprint
    f = {x["name"]: x for x in bp["fields"]}["virus"]
    assert f["D"] == 0.18 and f["decay"] == 2.9e-4
    assert f["dynamics"] == {"dt": 0.2, "substeps": 5}

def test_cell_coupling_attaches_to_actor_authored_field():
    virus = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5}]})
    mac = Actor.from_dict({"actor": "m", "type_name": "M", "size": 25,
        "capabilities": [{"verb": "secretes", "field": "virus", "rate": 0.3}]})
    f = {x["name"]: x for x in actors_to_blueprint([virus, mac], {}).blueprint["fields"]}["virus"]
    assert {"type": "M", "rate": 0.3} in f["secretion"]

def test_field_actor_overrides_env_field_keeps_coupling():
    env = {"fields": [{"name": "virus", "D": 1.0, "decay": 1.0, "dynamics": {"dt": 1.0, "substeps": 1}}]}
    virus = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5},
                         {"verb": "decays", "rate": 2.9e-4}]})
    mac = Actor.from_dict({"actor": "m", "type_name": "M", "size": 25,
        "capabilities": [{"verb": "consumes", "field": "virus", "rate": 0.1}]})
    f = {x["name"]: x for x in actors_to_blueprint([virus, mac], env).blueprint["fields"]}["virus"]
    assert f["D"] == 0.18 and {"type": "M", "rate": 0.1} in f["uptake"]

def test_env_field_without_actor_is_preserved():
    env = {"fields": [{"name": "ifn", "D": 7.8, "decay": 0.078, "dynamics": {"dt": 0.025, "substeps": 40}}]}
    bp = actors_to_blueprint([], env).blueprint
    assert {x["name"]: x for x in bp["fields"]}["ifn"]["D"] == 7.8

def test_duplicate_field_actor_errors():
    mk = lambda: Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5}]})
    diags = actors_to_blueprint([mk(), mk()], {}).diagnostics
    assert any(d["severity"] == "error" and "virus" in d["message"] for d in diags)
```

- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_field_actors_compile.py -v` → FAIL.
- [ ] **Step 3: Implement.** Add `_FIELD_ACTOR_VERBS` and `_field_actor`. In `actors_to_blueprint`: after seeding `fields` from the environment and clearing the per-type lists, **apply field-actors** (set `fields[type_name]` to `{"name", "D", "decay", "dynamics": {"dt","substeps"}}` from the `diffuses`/`decays` caps; a `type_name` already seeded by a field-actor this pass → duplicate-field `error`, last-wins). Partition the actor loop so field-actors are handled by `_field_actor` and cell-actors by the existing cell path; the "unknown field" check in `_field_verb` now passes because the field entry exists. Write `bp["fields"] = list(fields.values())` even when the environment had none but field-actors added some.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_compile.py -v` → PASS.
- [ ] **Step 5: Run existing compile suite** — `pytest tests/test_actors_compile.py tests/test_actors_golden.py -q` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(field-actors): author blueprint fields from field-actors"`

---

### Task 3: Compile-time field stability diagnostics

**Files:**
- Modify: `viva_multicell_blueprint/actors/compile.py`
- Test: `tests/test_field_actors_compile.py` (same file, add)

**Interfaces:**
- Consumes: the authored `fields` dict (Task 2).
- Produces: `_field_stability_diags(field: dict, diags: list) -> None` — mirrors `mechanism/fields.py::_check_stability` (`substeps*dt == 1`; the forward-Euler `D` bound) but appends `error`/`warning` diagnostics instead of raising. Called once per field in `actors_to_blueprint`.

- [ ] **Step 1: Write the failing tests**

```python
def test_unstable_substeps_diagnoses_not_raises():
    bad = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 3}]})  # 0.6 != 1
    diags = actors_to_blueprint([bad], {}).diagnostics          # must not raise
    assert any(d["severity"] == "error" and "virus" in d["message"] for d in diags)

def test_stable_field_no_stability_diag():
    ok = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5}]})
    diags = actors_to_blueprint([ok], {}).diagnostics
    assert not any("stab" in d["message"].lower() or "unstable" in d["message"].lower() for d in diags)
```

- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_field_actors_compile.py -k stability -v` → FAIL.
- [ ] **Step 3: Implement** `_field_stability_diags` (copy the two conditions from `mechanism/fields.py::_check_stability`, `ndim=2`; emit diagnostics). Call it per field near the end of `actors_to_blueprint`, before `validate_blueprint`. Do **not** touch `mechanism/fields.py`.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_compile.py -k stability -v` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(field-actors): compile-time field stability diagnostics"`

---

### Task 4: Reverse-lift fields into field-actors

**Files:**
- Modify: `viva_multicell_blueprint/actors/reverse.py`
- Test: `tests/test_field_actors_reverse.py`

**Interfaces:**
- Consumes: `Actor(kind="field", ...)` (Task 1), the authored `fields:` shape (Task 2).
- Produces: `blueprint_to_actors` additionally returns one `kind="field"` actor per `bp["fields"]` entry (`type_name=name`, caps `diffuses{D,dt,substeps}` + `decays{rate}`), alongside the cell-actors it already lifts.

- [ ] **Step 1: Write the failing tests**

```python
def test_fields_lift_to_field_actors():
    env = {"fields": [{"name": "virus", "D": 0.18, "decay": 2.9e-4, "dynamics": {"dt": 0.2, "substeps": 5}}]}
    acts = blueprint_to_actors(env)
    virus = next(a for a in acts if a.kind == "field" and a.type_name == "virus")
    caps = {c["verb"]: c for c in virus.capabilities}
    assert caps["diffuses"]["D"] == 0.18 and caps["diffuses"]["substeps"] == 5
    assert caps["decays"]["rate"] == 2.9e-4

def test_field_roundtrip_through_blueprint():
    env = {"fields": [{"name": "virus", "D": 0.18, "decay": 2.9e-4, "dynamics": {"dt": 0.2, "substeps": 5}}]}
    acts = blueprint_to_actors(env)
    f = {x["name"]: x for x in actors_to_blueprint(acts, {}).blueprint["fields"]}["virus"]
    assert f["D"] == 0.18 and f["decay"] == 2.9e-4 and f["dynamics"] == {"dt": 0.2, "substeps": 5}
```

- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_field_actors_reverse.py -v` → FAIL.
- [ ] **Step 3: Implement** — in `blueprint_to_actors`, after building cell-actors, append a field-actor for each `bp.get("fields")` entry; read `dynamics` with defaults `{dt:1.0, substeps:1}`. Leave the existing per-type→cell-capability lift untouched.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_reverse.py -v` → PASS.
- [ ] **Step 5: Run existing reverse suite** — `pytest tests/test_actors_reverse.py -q` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(field-actors): reverse-lift fields into field-actors"`

---

### Task 5: Ship field-actor templates

**Files:**
- Create: `viva_multicell_blueprint/actors/templates/{virus,ifn,chemokine,il10}.yaml`
- Test: `tests/test_field_actors_templates.py`

**Interfaces:**
- Consumes: `load_actor`/`list_actors` (unchanged), `Actor.kind` (Task 1).
- Produces: four shipped `kind: field` templates discoverable via `load_actor(<name>)` / `list_actors()`.

- [ ] **Step 1: Write the failing tests**

```python
def test_field_templates_load():
    for name, D, decay, dt, substeps in [
        ("virus", 0.17882616694562153, 0.00028612186711299444, 0.2, 5),
        ("ifn", 7.793793725154791, 0.07793793725154792, 0.025, 40),
        ("chemokine", 15.60770650326941, 0.006243082601307764, 0.0125, 80),
        ("il10", 4.900981940788802, 0.001960392776315521, 0.04, 25)]:
        a = load_actor(name)
        assert a.kind == "field" and a.type_name == name
        caps = {c["verb"]: c for c in a.capabilities}
        assert caps["diffuses"]["D"] == D and caps["diffuses"]["dt"] == dt
        assert caps["diffuses"]["substeps"] == substeps and caps["decays"]["rate"] == decay
```

- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_field_actors_templates.py -v` → FAIL (`virus` not found).
- [ ] **Step 3: Implement** — write the four YAML files, params verbatim from `workspace/blueprints/atlas_1_epithelium.yaml` (values in the test above). Each: `actor`, `kind: field`, `type_name`, `label`, `capabilities: [diffuses{D,dt,substeps}, decays{rate}]`.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_templates.py -v` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(field-actors): ship virus/ifn/chemokine/il10 field templates"`

---

### Task 6: `actors_to_composite` seam

**Files:**
- Modify: `viva_multicell_blueprint/actors/compile.py`, `viva_multicell_blueprint/actors/__init__.py`
- Test: `tests/test_field_actors_composite.py`

**Interfaces:**
- Consumes: `actors_to_blueprint` (Task 2), the existing `viva_multicell_blueprint.compile.compile`.
- Produces: `actors_to_composite(actors, environment=None, backend="cpm", options=None) -> tuple[dict, list]` returning `(composite_document, diagnostics)`; exported from `actors/__init__.py`.

- [ ] **Step 1: Write the failing test**

```python
def test_actors_to_composite_builds_runnable_bigraph():
    from viva_multicell_blueprint.actors import actors_to_composite
    from process_bigraph import Composite
    from viva_multicell_blueprint.core import build_core
    cells = blueprint_to_actors(load_sego_env())      # helper: the committed Sego blueprint dict
    comp_doc, diags = actors_to_composite(cells, load_sego_env(), backend="cpm")
    assert "state" in comp_doc
    core = build_core()
    Composite({"state": comp_doc["state"]}, core=core).run(1)   # 1-step smoke
```

- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_field_actors_composite.py -v` → FAIL (`actors_to_composite` undefined).
- [ ] **Step 3: Implement** `actors_to_composite` per the design's seam sketch: call `actors_to_blueprint`, then **lazy-import** `viva_multicell_blueprint.compile.compile` and the canonicalization `sego.py` uses (`_load_blueprint`/canonical), call `compile(bp, backend, options)`, return `(composite, result.diagnostics)`. Add to `actors/__init__.py` `__all__` and imports. Match `sego.py`'s blueprint-loading exactly.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_composite.py -v` → PASS.
- [ ] **Step 5: Full suite** — `pytest tests/ -q` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(field-actors): actors_to_composite seam (actors -> full process bigraph)"`

---

## Notes for the executor

- Run tests with the worktree on `PYTHONPATH` (editable install points at the canonical checkout): `PYTHONPATH=$(pwd) .venv/bin/pytest ...`, after verifying `python -c "import viva_multicell_blueprint, os; print(viva_multicell_blueprint.__file__)"` resolves inside this worktree.
- Task 6's `load_sego_env` helper reads the committed Sego blueprint the same way `test_actors_reverse.py` / `sego.py` do — reuse that, don't invent a fixture.
