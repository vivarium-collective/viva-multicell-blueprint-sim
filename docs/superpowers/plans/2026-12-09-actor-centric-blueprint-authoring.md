# Actor-centric Blueprint Authoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an actor-centric authoring layer to Blueprint Studio: describe cells as actors with capabilities, reuse them from a library, and Compile them down into the existing process-centric blueprint YAML.

**Architecture:** Approach 2 (sim-canonical). A new `viva_multicell_blueprint/actors/` package owns the Actor schema, a tested `actors_to_blueprint()` compiler, and a workspace-local library + shipped templates. The existing `blueprint-studio` plugin gains `/actors` and `/compile` routes (lazy-importing `actors`, so plugin *load* stays import-light). The studio page gets an **Actors** panel above the model view whose **Compile** button calls `/compile`.

**Tech Stack:** Python 3 + pytest; FastAPI (plugin routes); PyYAML; the existing `viva_multicell_blueprint.blueprint` + `compile` modules; vanilla-JS static page.

**Spec:** `docs/superpowers/specs/2026-12-09-actor-centric-blueprint-authoring-design.md` (read it alongside this plan).

## Global Constraints

- Package **import name** `viva_multicell_blueprint`; **dist** `viva-multicell-blueprint-sim`. This is a git worktree: editable-install it first (`uv pip install -e . --no-deps`) or prepend `PYTHONPATH=$(pwd)` so tests hit the worktree, not the canonical checkout.
- **Plugin import-light (load-bearing):** `plugin.py` imports ONLY stdlib / `fastapi` / `vivarium_workbench.plugins` at module scope. Route handlers that need the compiler/library **lazy-import** `from viva_multicell_blueprint import actors` *inside the handler*. Never import `actors` (or any heavy sibling) at module scope in `plugin.py`.
- Compiled blueprints MUST pass `viva_multicell_blueprint.blueprint.schema.validate()` (zero errors); canonical-contract issues surface as warnings via `validate_blueprint`, not exceptions.
- The blueprint YAML format the simulators consume **does not change**. Compile emits **flat_v1** (the shape `Blueprint.from_dict` normalizes to).
- **Recruitment vocab is closed:** lineages `macrophage→M`, `nk→K`, `cd8→E`; inflow keys `macrophage_inflow` / `nk_inflow` / `cd8_inflow` (per `compile/_shared.py::_counts_node`).
- Actor files are **portable**: self-contained, referencing environment only by field name. No workspace paths baked in.
- **No AI attribution** in commit messages or any PR text (no `Co-Authored-By`, no "Generated with" footer).

## Review Focus

- **Idempotence:** compiling the same actors twice must not duplicate `adhesion` rows, a field's per-type `chemotaxis`/`secretion`/`uptake` entries, or `rules`. → Task 2.
- **Adhesion disagreement:** two actors' profiles giving a reversed pair unequal strengths (M–H=20 vs H–M=15) must yield a **diagnostic**, never the raw `ValueError` `compile/adhesion.py` throws on unequal reversed duplicates. → Task 2.
- **Unknown recruited lineage:** a `recruited` capability whose `lineage` isn't macrophage/nk/cd8 must produce a diagnostic, not a silent no-op or `KeyError`. → Task 3.
- **Dangling placement type:** preserved `initial_state` referencing a type no actor provides must produce a diagnostic (else cells build untyped). → Task 2.
- **Dangling field reference:** a `chemotaxis`/`secretes`/`consumes` capability naming a field absent from the model's `fields` must produce a diagnostic. → Task 2.

---

### Task 1: Actor data model

**Files:**
- Create: `viva_multicell_blueprint/actors/__init__.py` (re-export `Actor`)
- Create: `viva_multicell_blueprint/actors/model.py`
- Test: `tests/test_actors_model.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  ```python
  @dataclass
  class Actor:
      actor: str                 # stable id (reuse key)
      type_name: str             # -> cell_types[].name
      size: float                # -> cell_types[].target_size
      label: str = ""
      mobile: bool | None = None
      template: str | None = None
      adhesion: dict[str, float] = field(default_factory=dict)   # keys: self|medium|default|<type_name>
      capabilities: list[dict] = field(default_factory=list)     # [{"verb": str, **params}]
      @classmethod
      def from_dict(cls, d: dict) -> "Actor": ...
      def to_dict(self) -> dict: ...   # round-trips; omits None/empty optionals
  ```

- [ ] **Step 1: Write the failing test** in `tests/test_actors_model.py`:
```python
def test_actor_from_dict_round_trips():
    d = {"actor": "macrophage", "label": "Macrophage", "type_name": "M", "size": 25,
         "template": "phagocyte", "adhesion": {"self": 25, "medium": 10, "default": 20},
         "capabilities": [{"verb": "chemotaxis", "field": "virus", "strength": 5000}]}
    assert Actor.from_dict(d).to_dict() == d

def test_actor_requires_id_type_and_size():
    with pytest.raises((KeyError, TypeError, ValueError)):
        Actor.from_dict({"label": "x"})
```
- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_actors_model.py -v` → FAIL (module/class missing).
- [ ] **Step 3: Implement `Actor` in `viva_multicell_blueprint/actors/model.py`** with the signature above; `from_dict` requires `actor`, `type_name`, `size`; `to_dict` omits `None`/empty `mobile`/`template`/`adhesion`/`capabilities` so round-trip equals the minimal input. Re-export from `actors/__init__.py`.
- [ ] **Step 4: Run to verify it passes** — same command → PASS.
- [ ] **Step 5: Commit** — `git add viva_multicell_blueprint/actors tests/test_actors_model.py && git commit -m "feat(actors): Actor data model"`

---

### Task 2: Compile core — identity, adhesion, field & rule verbs, merge, diagnostics

**Files:**
- Create: `viva_multicell_blueprint/actors/compile.py`
- Modify: `viva_multicell_blueprint/actors/__init__.py` (re-export `actors_to_blueprint`, `CompileResult`)
- Test: `tests/test_actors_compile.py`

**Interfaces:**
- Consumes: `Actor` (Task 1); `viva_multicell_blueprint.blueprint.schema.validate_blueprint`; the `adhesion` lowering rules in `compile/adhesion.py` (symmetric, unequal-reversed → error).
- Produces:
  ```python
  @dataclass
  class CompileResult:
      blueprint: dict            # flat_v1
      diagnostics: list[dict]    # [{"severity": "error"|"warning", "path": str, "message": str}]
  def actors_to_blueprint(actors: list[Actor], environment: dict | None = None) -> CompileResult: ...
  ```
  Behavior: normalize `environment` to flat (via `Blueprint.from_dict` or equivalent); **preserve** `domain`, field *definitions* (`D`/`decay`/`dynamics`), `initial_state`, mechanics engine, `systemic_ode`; **replace** actor-owned content: `cell_types`, `adhesion`, `rules`, and each field's per-type `chemotaxis`/`secretion`/`uptake` lists. Append `validate_blueprint(result)` diagnostics. Verb mapping per the spec table:
  - identity → `cell_types[] {name:type_name, target_size:size, mobile?}`
  - `adheres`/`adhesion` dict → `adhesion[] {a,b,strength}`, `self`→type_name, `medium`→"medium", `default`→every other type; de-dup symmetric pairs.
  - `chemotaxis`/`secretes`/`consumes {field, strength|rate}` → append to that field's `chemotaxis`/`secretion`/`uptake`.
  - `kills {target, rate_expr, to?}` → `rules += {type:"kill", killer:type_name, target, to:(to or "D"), rate_expr}`.
  - `becomes {to, rate_expr}` → `rules += {type:"transition", from:type_name, to, rate_expr}`.
  (The `recruited` verb is added in Task 3; here it is accepted but no-ops with a "handled in recruitment" marker, OR leave unhandled — Task 3 owns it.)

- [ ] **Step 1: Write the failing tests** in `tests/test_actors_compile.py` (one actor per behavior, compiled against a minimal environment holding `domain` + a `fields:[{name:virus,D:1,decay:0.1}]` + `initial_state`):
```python
def test_identity_and_kills_emit_cell_type_and_killer_rule():
    r = actors_to_blueprint([Actor.from_dict(
        {"actor":"m","type_name":"M","size":25,
         "capabilities":[{"verb":"kills","target":"I","rate_expr":"k"}]})], ENV)
    assert {"name":"M","target_size":25} in r.blueprint["cell_types"]
    kill = [x for x in r.blueprint["rules"] if x["type"]=="kill"][0]
    assert kill["killer"]=="M" and kill["target"]=="I" and kill["to"]=="D"

def test_chemotaxis_appends_to_existing_field_preserving_definition():
    r = actors_to_blueprint([Actor.from_dict(
        {"actor":"m","type_name":"M","size":25,
         "capabilities":[{"verb":"chemotaxis","field":"virus","strength":5000}]})], ENV)
    virus = [f for f in r.blueprint["fields"] if f["name"]=="virus"][0]
    assert virus["D"]==1 and virus["decay"]==0.1                       # definition preserved
    assert {"type":"M","strength":5000} in virus["chemotaxis"]

def test_compile_is_idempotent():
    a = [Actor.from_dict({"actor":"m","type_name":"M","size":25,
         "capabilities":[{"verb":"chemotaxis","field":"virus","strength":5000}]})]
    once = actors_to_blueprint(a, ENV).blueprint
    twice = actors_to_blueprint(a, once).blueprint
    assert twice["fields"] == once["fields"] and twice["adhesion"] == once["adhesion"]

def test_adhesion_conflict_is_a_diagnostic_not_a_crash():
    actors = [Actor.from_dict({"actor":"m","type_name":"M","size":25,"adhesion":{"H":20}}),
              Actor.from_dict({"actor":"h","type_name":"H","size":25,"adhesion":{"M":15}})]
    r = actors_to_blueprint(actors, ENV)                               # must NOT raise
    assert any("adhesion" in d["path"] and d["severity"]=="error" for d in r.diagnostics)

def test_placement_type_without_actor_is_a_diagnostic():
    env = {**ENV, "initial_state": {"cells":[{"id":1,"type":"GHOST","centroid":[0,0]}]}}
    r = actors_to_blueprint([Actor.from_dict({"actor":"m","type_name":"M","size":25})], env)
    assert any("GHOST" in d["message"] for d in r.diagnostics)

def test_dangling_field_reference_is_a_diagnostic():
    r = actors_to_blueprint([Actor.from_dict(
        {"actor":"m","type_name":"M","size":25,
         "capabilities":[{"verb":"secretes","field":"NOPE","rate":1}]})], ENV)
    assert any("NOPE" in d["message"] for d in r.diagnostics)

def test_compiled_blueprint_validates():
    r = actors_to_blueprint([Actor.from_dict({"actor":"h","type_name":"H","size":25,
        "capabilities":[{"verb":"becomes","to":"I","rate_expr":"beta*V"}]})], ENV)
    assert [d for d in r.diagnostics if d["severity"]=="error"] == []
```
- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_actors_compile.py -v` → FAIL (`actors_to_blueprint` missing).
- [ ] **Step 3: Implement `actors_to_blueprint` + `CompileResult` in `actors/compile.py`.** One internal helper per verb; fold over actors into a working copy of the normalized environment. For adhesion, build a `{frozenset({a,b}): strength}` map and emit rows; on an existing key with a different strength, append an `error` diagnostic keyed `path="adhesion"` and skip the conflicting row (do not call the lowering that raises). After assembling, collect every `type_name`; for each type referenced in `initial_state` (`cells[].type`, `block.type`, `extra_blocks[].type`, `infected_seed.type`) not in that set, append a diagnostic naming it. For each field-referencing capability whose field is absent from `fields`, append a diagnostic naming the field. Finally append `validate_blueprint(blueprint)`.
- [ ] **Step 4: Run to verify they pass** — same command → PASS.
- [ ] **Step 5: Commit** — `git commit -am "feat(actors): actors_to_blueprint core compiler + diagnostics"`

---

### Task 3: Recruitment pull-in (`recruited` capability)

**Files:**
- Modify: `viva_multicell_blueprint/actors/compile.py`
- Create: `viva_multicell_blueprint/actors/templates/price_ode.default.yaml` (the `price_ode` block copied from `tests/fixtures/price_ode_params.yaml`)
- Test: add to `tests/test_actors_compile.py`

**Interfaces:**
- Consumes: Task 2's `actors_to_blueprint` fold; the recruitment wiring in `compile/_shared.py` (`immune.types` driver→type, latent `extra_blocks`, `systemic_ode.params`); `compile/_shared.py::_immune_node` / `build_mechanism_state` for the acceptance check.
- Produces (folded into `actors_to_blueprint`, no new public signature): a `recruited {lineage}` capability emits, into the compiled blueprint —
  - `immune.types[<lineage>_inflow] = type_name` (lineage ∈ {macrophage→M, nk→K, cd8→E});
  - a latent pool appended to `initial_state.extra_blocks` for `type_name` (default shape/margin; overridable if the actor supplies `latent_pool: {count, margin}`);
  - if the environment has no `systemic_ode`, inject `{"params": <DEFAULT_PRICE_ODE>}` and add a `warning` diagnostic that Compile supplied it; if it has one, keep it.
  - Module constant `DEFAULT_PRICE_ODE` loaded once from `templates/price_ode.default.yaml`.

- [ ] **Step 1: Write the failing tests**:
```python
def test_recruited_emits_immune_types_and_injects_ode():
    r = actors_to_blueprint([Actor.from_dict({"actor":"m","type_name":"M","size":25,
        "capabilities":[{"verb":"recruited","lineage":"macrophage"}]})], ENV)  # ENV has no systemic_ode
    assert r.blueprint["immune"]["types"]["macrophage_inflow"] == "M"
    assert r.blueprint["systemic_ode"]["params"]                              # injected default
    assert any("systemic_ode" in d["message"].lower() for d in r.diagnostics) # flagged
    assert any(b.get("type")=="M" for b in r.blueprint["initial_state"].get("extra_blocks",[]))

def test_recruited_unknown_lineage_is_a_diagnostic():
    r = actors_to_blueprint([Actor.from_dict({"actor":"x","type_name":"X","size":25,
        "capabilities":[{"verb":"recruited","lineage":"eosinophil"}]})], ENV)
    assert any("eosinophil" in d["message"] or "lineage" in d["message"] for d in r.diagnostics)

def test_recruited_keeps_existing_systemic_ode():
    env = {**ENV, "systemic_ode": {"params": {"sentinel": 1}}}
    r = actors_to_blueprint([Actor.from_dict({"actor":"m","type_name":"M","size":25,
        "capabilities":[{"verb":"recruited","lineage":"macrophage"}]})], env)
    assert r.blueprint["systemic_ode"]["params"] == {"sentinel": 1}
```
- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_actors_compile.py -k recruited -v` → FAIL.
- [ ] **Step 3: Copy the `price_ode:` block** from `tests/fixtures/price_ode_params.yaml` into `actors/templates/price_ode.default.yaml` (keep it under a top-level key you load as the params dict). **Implement** the `recruited` branch in `actors_to_blueprint` per the Produces block: map lineage via `LINEAGES = {"macrophage":"M","nk":"K","cd8":"E"}` and `INFLOW = {"macrophage":"macrophage_inflow", ...}`; unknown lineage → diagnostic + skip; inject `DEFAULT_PRICE_ODE` only when `systemic_ode` absent.
- [ ] **Step 4: Run to verify they pass** — same command → PASS.
- [ ] **Step 5: Commit** — `git commit -am "feat(actors): recruited capability pulls in recruitment stack"`

---

### Task 4: Acceptance — Sego-like golden + recruiting build

**Files:**
- Test: `tests/test_actors_golden.py`

**Interfaces:**
- Consumes: `actors_to_blueprint` (Tasks 2–3); `viva_multicell_blueprint.blueprint.model.Blueprint`; a backend builder for the "mechanics node builds" check (reuse whatever `tests/test_mechanics_contract.py` / `tests/test_compile.py` use — e.g. `compile.to_cpm` + `build_mechanism_state`).
- Produces: no product code — this is the acceptance gate for the whole mapping (anti-goals #1/#2).

- [ ] **Step 1: Write the failing test** — author an in-repo Sego-like actor set *in the test* (no external file): epithelial lineage `H` (`becomes I`), `I` (`becomes D`), minimal `D`; phagocyte `M` (`chemotaxis virus`, `kills I`, `recruited macrophage`); `NK`/`CD8` (`recruited nk`/`cd8`). Compile against a minimal environment (`domain`, `fields` for `virus`/`ifn`, an `initial_state` with a main `block` + `infected_seed`).
```python
def test_sego_like_actors_compile_validate_and_build():
    r = actors_to_blueprint(SEGO_LIKE_ACTORS, SEGO_ENV)
    assert [d for d in r.diagnostics if d["severity"]=="error"] == []   # validates
    bp = Blueprint.from_dict(r.blueprint)                               # parses
    state = build_mechanism_state(bp)                                   # mechanism nodes build
    assert "immune" in state and "systemic_ode" in state               # recruitment wired
```
- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_actors_golden.py -v` → FAIL (until the actor set + env are right).
- [ ] **Step 3: Adjust the test's actor set / env** (not the compiler) until it compiles clean, parses, and the mechanism state builds with the immune + ODE nodes present. If a real gap in the compiler surfaces, fix it in `actors/compile.py` and note it.
- [ ] **Step 4: Run to verify it passes** — same command → PASS.
- [ ] **Step 5: Commit** — `git commit -am "test(actors): Sego-like golden + recruiting build acceptance"`

---

### Task 5: Actor library + starter templates

**Files:**
- Create: `viva_multicell_blueprint/actors/library.py`
- Create: `viva_multicell_blueprint/actors/templates/{phagocyte,epithelium,cytotoxic_lymphocyte}.yaml`
- Modify: `viva_multicell_blueprint/actors/__init__.py` (re-export `list_actors`, `load_actor`, `save_actor`)
- Test: `tests/test_actor_library.py`

**Interfaces:**
- Consumes: `Actor` (Task 1); `viva_multicell_blueprint._workspace.workspace_root`.
- Produces:
  ```python
  TEMPLATES_DIR = Path(__file__).parent / "templates"
  def actors_dir() -> Path: ...                 # workspace_root()/"workspace"/"actors", created on save
  def list_actors() -> dict: ...                # {"templates":[summary], "library":[summary]}; summary={"actor","label","type_name","source"}
  def load_actor(actor_id: str) -> Actor: ...   # library wins over template on id clash
  def save_actor(actor: Actor) -> Path: ...     # writes actors_dir()/f"{actor.actor}.yaml", no prompt
  ```
  `price_ode.default.yaml` is NOT an actor template — exclude it from `list_actors`.

- [ ] **Step 1: Write the failing tests** (use `tmp_path` + monkeypatch of `workspace_root`):
```python
def test_templates_load_and_validate():
    tpls = list_actors()["templates"]
    assert {"phagocyte","epithelium","cytotoxic_lymphocyte"} <= {t["actor"] for t in tpls}
    for t in tpls: assert isinstance(load_actor(t["actor"]), Actor)

def test_save_then_load_round_trips(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "workspace_root", lambda: tmp_path)
    a = Actor.from_dict({"actor":"myM","type_name":"M","size":25})
    p = save_actor(a); assert p.exists()
    assert load_actor("myM").to_dict() == a.to_dict()

def test_library_overrides_template_on_id_clash(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "workspace_root", lambda: tmp_path)
    save_actor(Actor.from_dict({"actor":"phagocyte","type_name":"M","size":99}))
    assert load_actor("phagocyte").size == 99
```
- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_actor_library.py -v` → FAIL.
- [ ] **Step 3: Author the three template YAMLs** (self-contained Actors; `phagocyte`=M with chemotaxis/kills/recruited macrophage, `epithelium`=H with becomes I, `cytotoxic_lymphocyte`=CD8 with recruited cd8 + kills I) and **implement `library.py`** per the signatures; `list_actors` skips non-actor files (anything lacking an `actor` key, e.g. `price_ode.default.yaml`).
- [ ] **Step 4: Run to verify they pass** — same command → PASS.
- [ ] **Step 5: Commit** — `git commit -am "feat(actors): workspace library + starter templates"`

---

### Task 6: Plugin routes (`/actors`, `/compile`)

**Files:**
- Modify: `viva_multicell_blueprint/plugin.py` (add routes to the existing `router`; keep module imports light)
- Test: `tests/test_actors_plugin.py`

**Interfaces:**
- Consumes: `actors.list_actors/load_actor/save_actor/Actor` (Tasks 1,5); `actors.actors_to_blueprint` (Tasks 2,3). All imported **inside handlers**.
- Produces (served under `/api/plugins/blueprint-studio`):
  - `GET  /actors` → `list_actors()`
  - `GET  /actors/{actor_id}` → `load_actor(actor_id).to_dict()` (404 if missing)
  - `POST /actors/{actor_id}` → `save_actor(Actor.from_dict(body))` → `{"saved": "<path>"}`
  - `POST /compile` → body `{"actors":[...], "environment": {...}}` → `{"yaml": <flat_v1 yaml str>, "diagnostics":[...]}`

- [ ] **Step 1: Write the failing tests** in `tests/test_actors_plugin.py` (mirror `tests/test_blueprint_studio_plugin.py`'s import-light loader + FastAPI `TestClient` over `router`):
```python
def test_plugin_module_is_import_light():
    # loading plugin.py must not import the heavy package/engines
    import importlib, sys
    mod = importlib.import_module("viva_multicell_blueprint.plugin")
    assert mod  # and (as existing test asserts) no engine modules pulled in at import

def test_compile_route_returns_flat_yaml_and_diagnostics():
    client = TestClient(app_with(router))
    body = {"actors":[{"actor":"h","type_name":"H","size":25,
            "capabilities":[{"verb":"becomes","to":"I","rate_expr":"beta"}]}],
            "environment": MIN_ENV}
    res = client.post("/compile", json=body).json()
    assert "cell_types:" in res["yaml"] and isinstance(res["diagnostics"], list)

def test_actors_route_lists_templates():
    client = TestClient(app_with(router))
    assert "phagocyte" in {t["actor"] for t in client.get("/actors").json()["templates"]}
```
- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_actors_plugin.py -v` → FAIL.
- [ ] **Step 3: Add the four routes to `router` in `plugin.py`**, each lazy-importing `from viva_multicell_blueprint import actors`; `/compile` builds `[Actor.from_dict(a) for a in body["actors"]]`, calls `actors_to_blueprint(..., body.get("environment"))`, and `yaml.safe_dump`s `result.blueprint`. Keep the `registry:run` route and the import-light module header untouched. Do **not** add new capabilities for read/compile; add a filesystem-write capability for the save route only if `test_blueprint_studio_plugin.py`'s access pattern requires one (otherwise `save_actor` writes directly). Leave `/compile` + `/actors` off `ai_excluded` unless the save route needs guarding.
- [ ] **Step 4: Run to verify they pass** — same command → PASS; also re-run `pytest tests/test_blueprint_studio_plugin.py -v` → still PASS (import-light intact).
- [ ] **Step 5: Commit** — `git commit -am "feat(actors): /actors and /compile plugin routes"`

---

### Task 7: Blueprint Studio — Actors panel + Compile button

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html`
- Test: `tests/test_actors_studio_ui.py` (static-content guard) + manual dev-preview

**Interfaces:**
- Consumes: the `/actors` + `/compile` routes (Task 6); the existing `PLUGIN_API` base + `#bp` YAML box + `render()` already in the page.
- Produces: an **Actors** panel above the Structured/YAML tabs with: actor cards (identity + adhesion + capability list), **+ from template** (GET `/actors` → instantiate), **⤓ from library** (same list, `source=="library"`), **+ cap** (verb picker + param form), **★ save** (POST `/actors/{id}`), and **Compile ↓** (POST `/compile` with the cards + current `#bp` as `environment`, then set `#bp` to `res.yaml`, call `render()`, and show `res.diagnostics` inline).

- [ ] **Step 1: Write the failing static guard** in `tests/test_actors_studio_ui.py`:
```python
def test_studio_page_has_actors_panel_and_compile_wiring():
    html = (STATIC_DIR / "blueprint_studio.html").read_text()
    assert 'id="actors-panel"' in html
    assert "/compile" in html and "/actors" in html
    assert "render(" in html            # compiled YAML is re-rendered
```
- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_actors_studio_ui.py -v` → FAIL.
- [ ] **Step 3: Add the Actors panel markup + JS to `blueprint_studio.html`** above the existing Structured/YAML view: an `#actors-panel` container, card rendering from an in-page `actors` array, the template/library pickers hitting `${PLUGIN_API}/actors`, the capability editor, `★ save` → `POST ${PLUGIN_API}/actors/${id}`, and `Compile ↓` → `POST ${PLUGIN_API}/compile` → `$("#bp").value = res.yaml; render(res.yaml);` + a diagnostics list. Follow the page's existing style/helpers.
- [ ] **Step 4: Verify** — `pytest tests/test_actors_studio_ui.py -v` → PASS. Then **manual dev-preview**: run the workbench with `VIVARIUM_WORKBENCH_PLUGINS=blueprint-studio` against this worktree, open Blueprint Studio, add an actor from a template, press **Compile ↓**, confirm the YAML box fills with a valid blueprint and diagnostics render. (Document the check in the PR; no automated browser test in this repo.)
- [ ] **Step 5: Commit** — `git commit -am "feat(actors): Actors panel + Compile button in Blueprint Studio"`

---

## Notes for the executor

- After Task 6, enabling the plugin end-to-end for the dev-preview may need the workspace venv bumped to a workbench that has `vivarium_workbench.plugins.access` (as the Spec Propagation Map work found). That's a preview-env step, not a code change.
- This branch targets `viva-multicell-blueprint-sim`; the workspace repo pin/tag bump to consume the new version is a follow-up PR, not part of this plan.
