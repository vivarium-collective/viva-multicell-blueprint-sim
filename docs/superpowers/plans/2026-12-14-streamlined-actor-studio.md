# Streamlined actor studio — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reorganize Blueprint Studio into a linear Actors → Assemble → Compile → Run → Results spine and add read-only JSON views at the actor and assembled-blueprint stages, reusing the existing `/spec` composite viewer for the Compile stage.

**Architecture:** A frontend-only change to the single self-contained SPA `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html`, plus one 1-line doc comment in `composites/pipeline.py`. No new backend routes, capabilities, or run-path changes. JSON is rendered client-side from data already on the page, through one reusable panel factored out of the existing spec viewer. Tests follow the repo's static-assertion convention (`tests/test_actors_studio_ui.py`: read the HTML, assert markers/wiring).

**Tech Stack:** Vanilla JS in `blueprint_studio.html` (js-yaml loaded from CDN, already present); Python/pytest static-assertion UI tests.

**Spec:** `docs/superpowers/specs/2026-12-14-streamlined-actor-studio-design.md`

## Global Constraints

- **No new backend routes, capabilities, or server code.** `plugin.py` is untouched; the import-light contract (`tests/test_blueprint_studio_plugin.py`) stays green unchanged.
- **Reuse `/spec` for the composite JSON** — do not add a parallel composite path. The Compile-stage composite view is the existing `_specCurrent`/`_specFetch` flow, relocated.
- **JSON is read-only** (inspect/copy/download). YAML stays the editable + on-disk format. No JSON persistence.
- **Every existing control survives** the reorg: template picker, actor cards, structured/raw-YAML views, the initial-state canvas, engine tiles (cpm/vertex/munk/**tri**/**divergence**), the subcellular tiles, Run, and saved runs (incl. per-run `⬓ Spec`).
- **One reusable JSON panel** (`jsonPanel`) renders all JSON (actor, blueprint, composite) — no duplicated copy/download code.

## Review Focus

- **A control is dropped or orphaned by the spine reorg** (e.g. the `divergence`/`tri` engine tiles, the raw-YAML `#bp` box, the structured editors, or the template picker) — Task 4's test asserts each still present; a reviewer should click through that each is still *reachable*, not just in the DOM.
- **The actor JSON view misrepresents the actor** — it must serialize the same object posted to `/compile`/`save` (the card's `a` minus `_uid`), not a re-derived guess. Pinned in Task 2.
- **The blueprint JSON mirror crashes on invalid/empty YAML** — `jsyaml.load` on a mid-edit or malformed `#bp` throws; the panel must show the parse error, not break the page. Pinned in Task 3.
- **Relocating the current-engine spec viewer breaks the per-run spec** in stage 5 (`_specForRun`, `blueprint_studio.html:1130,1208`) — these share `_specRender`/`jsonPanel`; Task 1 preserves that path and Task 4 leaves per-run spec in place. Pinned in Tasks 1 & 4.
- **The jsonPanel refactor drops Copy/Download or changes the rendered JSON** for the existing spec viewer — Task 1 asserts both are preserved.

---

### Task 1: Reusable `jsonPanel` component (refactor the spec viewer onto it)

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html` (`_specRender` at :1166, `_specCopy`/`_specDownload` at :1184-1185)
- Test: `tests/test_actors_studio_ui.py`

**Interfaces:**
- Produces: `jsonPanel(hostEl, obj, opts)` — renders `JSON.stringify(obj, null, 2)` in a monospace block with **Copy** and **Download .json** buttons; `opts = {filename?: string}` (default `"process-bigraph-spec.json"` to preserve current behavior). Used by Tasks 2, 3 and the relocated spec viewer in Task 4.
- Consumes: nothing new.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_actors_studio_ui.py`:

```python
def test_studio_has_reusable_json_panel_used_by_spec_viewer():
    html = STATIC.read_text()
    # one reusable JSON panel
    assert "function jsonPanel(" in html
    # the spec viewer renders THROUGH it (no duplicate copy/download logic)
    assert "jsonPanel(" in html
    # behavior preserved: JSON stringify + copy + download still present
    assert "JSON.stringify(" in html
    assert "Copy" in html and "Download .json" in html
```

- [ ] **Step 2: Run it, confirm it fails**

Run: `pytest tests/test_actors_studio_ui.py::test_studio_has_reusable_json_panel_used_by_spec_viewer -v`
Expected: FAIL (no `function jsonPanel(` yet).

- [ ] **Step 3: Implement `jsonPanel` and route the spec viewer through it**

In `blueprint_studio.html`: add `function jsonPanel(host, obj, opts){…}` that contains the body currently in `_specRender` (the `JSON.stringify`, the monospace block, the Copy and Download .json buttons wired to `_specCopy`/`_specDownload`), parameterized by `opts.filename`. Rewrite `_specRender(host, obj)` to call `jsonPanel(host, obj.document, {filename:"process-bigraph-spec.json"})` so the existing spec `document`-unwrapping stays identical. Keep `_specCopy`/`_specDownload` (or inline them into `jsonPanel`'s closure) so copy/download behavior is unchanged.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_actors_studio_ui.py -v`
Expected: PASS (new test + the existing `test_studio_page_has_actors_panel_and_compile_wiring`).

- [ ] **Step 5: Verify the spec route test is unaffected**

Run: `pytest tests/test_blueprint_studio_plugin.py -q`
Expected: PASS (backend `/spec` untouched).

- [ ] **Step 6: Commit**

```bash
git add viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html tests/test_actors_studio_ui.py
git commit -m "refactor(studio): factor reusable jsonPanel out of the spec viewer"
```

---

### Task 2: Per-actor JSON view (stage 1)

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html` (`renderActors` at :1329 and the card action dispatch at :1430)
- Test: `tests/test_actors_studio_ui.py`

**Interfaces:**
- Consumes: `jsonPanel` (Task 1); the actor object `a` and `actorOpen` open-set pattern already in `renderActors`.
- Produces: a per-card `⟨JSON⟩` toggle that renders the actor object (minus the internal `_uid`) via `jsonPanel`.

- [ ] **Step 1: Write the failing test**

```python
def test_actor_card_has_json_view():
    html = STATIC.read_text()
    # a per-actor JSON affordance wired through the reusable panel
    assert 'data-act="json"' in html            # the card action
    assert "actor-json" in html                  # the JSON host marker on a card
```

- [ ] **Step 2: Run it, confirm it fails**

Run: `pytest tests/test_actors_studio_ui.py::test_actor_card_has_json_view -v`
Expected: FAIL.

- [ ] **Step 3: Implement the actor JSON toggle**

In `renderActors`, add a `⟨JSON⟩` button to each card with `data-act="json"` and a hidden `.actor-json` host div. In the card action dispatch (near `:1430`, the `toggle`/`rm`/`rmcap` branch), add an `else if(act==="json")` branch that toggles the host and calls `jsonPanel(host, strippedActor, {filename: a.actor + ".actor.json"})`, where `strippedActor` is `a` without `_uid` — the **same** object shape posted at `:1476` (`actors.map(({_uid, ...a})=>a)`). Use a small helper or inline `const {_uid, ...clean} = a;`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_actors_studio_ui.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html tests/test_actors_studio_ui.py
git commit -m "feat(studio): per-actor JSON view (read-only, copy/download)"
```

---

### Task 3: Assembled-blueprint JSON view (stage 2)

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html` (near the `#bp` textarea at :244 and its surrounding controls)
- Test: `tests/test_actors_studio_ui.py`

**Interfaces:**
- Consumes: `jsonPanel` (Task 1); the `#bp` textarea holding the blueprint YAML; the already-loaded `jsyaml` global.
- Produces: a `⟨JSON⟩` control beside the raw-YAML box that mirrors the current blueprint as JSON, read-only, with a graceful parse-error path.

- [ ] **Step 1: Write the failing test**

```python
def test_blueprint_json_mirror_from_yaml():
    html = STATIC.read_text()
    assert "blueprint-json" in html             # the mirror host/button marker
    assert "jsyaml.load(" in html               # mirror derives from the edited YAML
    # parse errors are shown, not thrown
    assert "catch" in html
```

(Note: `catch` already appears elsewhere; the step adds a try/catch around the mirror's `jsyaml.load`. The reviewer confirms the new control is the one wrapped — see Step 3.)

- [ ] **Step 2: Run it, confirm it fails**

Run: `pytest tests/test_actors_studio_ui.py::test_blueprint_json_mirror_from_yaml -v`
Expected: FAIL on `"blueprint-json" in html`.

- [ ] **Step 3: Implement the blueprint JSON mirror**

Add a `⟨JSON⟩` button near the `#bp` raw-YAML box with a `#blueprint-json` host. On click: `try { const obj = jsyaml.load(document.getElementById("bp").value || ""); jsonPanel(host, obj ?? {}, {filename:"blueprint.json"}); } catch(e) { host.textContent = "YAML parse error: " + e.message; }` and toggle visibility. YAML stays the editor; this panel is a read-only mirror.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_actors_studio_ui.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html tests/test_actors_studio_ui.py
git commit -m "feat(studio): assembled-blueprint JSON mirror (read-only, parse-safe)"
```

---

### Task 4: Five-stage spine + relocate spec viewer + seam comment

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html` (section layout; engine tiles :252 + `#subcells` :262; spec button `#spec-current-btn` :275 → Compile stage)
- Modify: `viva_multicell_blueprint/composites/pipeline.py` (1-line seam comment at the `compile(bp, …)` call, :43-44)
- Test: `tests/test_actors_studio_ui.py`

**Interfaces:**
- Consumes: `jsonPanel` + the actor/blueprint views (Tasks 1-3); the existing `_specCurrent`/`jobFor` spec flow.
- Produces: the labeled five-stage layout; the relocated composite view; no interface other code consumes.

- [ ] **Step 1: Write the failing test**

```python
def test_studio_has_five_stage_spine_and_preserves_controls():
    html = STATIC.read_text()
    # five labeled stages
    for marker in ("stage-actors", "stage-assemble", "stage-compile", "stage-run", "stage-results"):
        assert marker in html, marker
    # the composite ("spec") viewer now lives in the compile stage and is the ONLY current-engine spec button
    assert html.count('id="spec-current-btn"') == 1
    # every engine survives the reorg, including tri + divergence
    for e in ("eng-cpm", "eng-vertex", "eng-munk", "eng-tri", "eng-divergence"):
        assert e in html, e
    # power controls still present: subcellular tiles, raw YAML, saved-run per-run spec
    assert 'id="subcells"' in html
    assert 'id="bp"' in html
    assert "_specForRun" in html
```

- [ ] **Step 2: Run it, confirm it fails**

Run: `pytest tests/test_actors_studio_ui.py::test_studio_has_five_stage_spine_and_preserves_controls -v`
Expected: FAIL on the `stage-*` markers.

- [ ] **Step 3: Reorganize into the five-stage spine**

Wrap/relabel the existing `.card` sections into five stage containers carrying `id`/`class` markers `stage-actors`, `stage-assemble`, `stage-compile`, `stage-run`, `stage-results` (a numbered-accordion or stepper — keep it simple; sections may stay always-visible). Assignment:
- **stage-actors**: the `#actors-panel` + template/library pickers.
- **stage-assemble**: the `Compile ↓`(`/compile`) + structured/raw-YAML views (`#bp`, `render`/`renderComponents`/`renderInitial`) + the initial-state canvas + the Task-3 blueprint JSON mirror.
- **stage-compile**: move the engine tiles (`.engines`, `:252`) and `#subcells` (`:262`) here, and move the `#spec-current-btn` + its output host here, relabeled (button text/title → "Compile → executable composite" / "process-bigraph composite (what runs)"). Remove the old copy next to Run (there must be exactly one `#spec-current-btn`).
- **stage-run**: the steps input + Run button + status.
- **stage-results**: the results surfacing + `renderSavedRuns` (per-run `⬓ Spec` unchanged).

Do not delete any control; only move/relabel. Keep all `jobFor`/`startRun`/engine-selection JS wiring intact (it keys off `data-e`/ids, not DOM position).

- [ ] **Step 4: Add the compile-by-rewrite seam comment**

In `composites/pipeline.py` at the `compile(bp, …)` call (`:43-44`), add a one-line comment, e.g.:
`# Swap point: this blueprint→composite translation is the seam a future compile-by-rewrite (elaborate∘dissolve) implementation would replace; /spec surfaces whatever composite it returns.`

- [ ] **Step 5: Run the UI + full suite**

Run: `pytest tests/test_actors_studio_ui.py -v`
Expected: PASS (all five UI tests).
Run: `pytest -q`
Expected: PASS (whole suite; no path this plan touched should regress — `test_blueprint_studio_plugin.py`, `test_actors_plugin.py`, `test_actors_compile.py`, `test_actors_reverse.py`, `test_studio_video.py`, `test_actor_library.py`).

- [ ] **Step 6: Commit**

```bash
git add viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html viva_multicell_blueprint/composites/pipeline.py tests/test_actors_studio_ui.py
git commit -m "feat(studio): linear Actors→Assemble→Compile→Run→Results spine; relocate spec viewer; mark compile seam"
```

---

## Self-review notes

- **Spec coverage:** every design deliverable maps to a task — reusable panel (T1), actor JSON (T2), blueprint JSON (T3), spine + relocate spec + seam note (T4); results-summary JSON and a new backend are explicit non-goals, so no task.
- **Type/name consistency:** `jsonPanel(host, obj, opts)` is defined in T1 and consumed by T2/T3/T4; `#spec-current-btn`, `#bp`, `#subcells`, `eng-*`, `_specForRun`, `data-act="json"` are the exact ids/markers in the current HTML.
- **Review Focus coverage:** control-drop (T4 test asserts each engine/control present), actor-JSON fidelity (T2 uses the `{_uid, ...a}` shape posted to `/compile`), blueprint-JSON parse safety (T3 try/catch), per-run-spec preservation (T1 keeps the shared render path; T4 asserts `_specForRun`), spec Copy/Download preserved (T1 test).
- **Proportion:** the plan is frontend-weighted with static-assertion tests (the repo's convention); its risk is a reviewer needs to *click through* that controls are reachable (static DOM presence ≠ usable) — called out in Review Focus so the final review exercises it.
