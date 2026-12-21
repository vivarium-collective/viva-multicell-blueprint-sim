# Field-actors in Blueprint Studio Implementation Plan (Piece 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Surface field-actors in Blueprint Studio — a Stage-1 **Fields** subsection to add/edit fields (PDE params) alongside cells — so Compile authors the full connected process bigraph from one actor surface.

**Architecture:** Front-end only except one line of backend. The compiler, `/compile`, and `/lift` already handle field-actors (Piece 1). This piece edits the single self-contained `blueprint_studio.html` to render/edit/add field-actor cards and cascade field renames, plus adds `kind` to `list_actors` summaries so the picker can group them.

**Tech Stack:** Vanilla JS in one HTML file (js-yaml via CDN); Python `actors/library.py`; pytest (string-level HTML assertions, per `tests/test_actors_studio_ui.py`).

**Spec:** `docs/superpowers/specs/2026-12-20-field-actors-studio-design.md`

## Global Constraints

- **Single-file, self-contained front-end:** all UI changes in `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html`. No build step, no new file loads.
- **Field-actor shape (Piece 1):** `{actor, kind:"field", type_name:<fieldname>, label?, capabilities:[{verb:"diffuses", D, dt, substeps}, {verb:"decays", rate}]}`.
- **Both-editable reconciliation is unchanged** — no Python compiler changes; field-actor overrides env at Compile; env-only fields preserved (Piece 1).
- **Verb vocabulary stays in step with Piece 1:** the JS field verbs are exactly `diffuses`, `decays` (matching `actors/compile.py::_FIELD_ACTOR_VERBS`).
- **No new routes;** `/compile`, `/lift`, `/actors`, `/run` and `plugin.py` imports unchanged. Only `actors/library.py::_summary` changes on the backend.

## Review Focus

- **Field template added via the picker must become a field-actor card, not a cell_type** — the added card carries `kind:"field"`, so Compile authors a `fields:` entry, not a bogus `cell_type`. (Task 3)
- **Field rename must rewrite every cell `field=<old>` reference** (and the env field name), or cell capabilities dangle. (Task 4)
- **Field delete leaves no dangling reference silently** — a cell that still names the deleted field gets a visible diagnostic (warn + leave). (Task 4)
- **Silent override** — a field-actor whose name matches an existing `#bp` field shows an "authors `<name>`" badge, so the Compile override isn't invisible. (Task 5)
- **Existing cell rendering unchanged** — `renderActors`' kind-branch must not alter cell cards; the existing `test_actors_studio_ui.py` assertions stay green. (Task 2)

> **JS runtime is not executed by tests** (this repo asserts on HTML source). Each front-end task's tests assert the implementing constructs exist; the end-of-branch review plus a manual Studio smoke (executor notes) are the behavioral check.

---

### Task 1: `list_actors` summaries carry `kind`

**Files:**
- Modify: `viva_multicell_blueprint/actors/library.py` (`_summary`)
- Test: `tests/test_field_actors_studio.py`

**Interfaces:**
- Produces: each `list_actors()` summary dict gains `"kind"` (default `"cell"`); the four field templates report `"field"`.

- [ ] **Step 1: Write the failing test**

```python
from viva_multicell_blueprint.actors.library import list_actors

def test_list_actors_tags_kind():
    cat = list_actors()
    by = {s["actor"]: s for s in cat["templates"]}
    assert by["virus"]["kind"] == "field"
    assert by["epithelium"]["kind"] == "cell"   # cell template defaults to "cell"
```

- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_field_actors_studio.py -v` → FAIL (`KeyError: 'kind'`).
- [ ] **Step 3: Implement** — in `_summary(d, source)` add `"kind": d.get("kind", "cell")` to the returned dict.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_studio.py -v` → PASS.
- [ ] **Step 5: Run existing library/plugin suites** — `pytest tests/test_actor_library.py tests/test_actors_plugin.py -q` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(field-studio): tag list_actors summaries with kind"`

---

### Task 2: Fields subsection + field-card rendering

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html`
- Test: `tests/test_field_actors_studio.py` (add)

**Interfaces:**
- Consumes: the field-actor shape (Piece 1).
- Produces: `FIELD_VERBS = ["diffuses","decays"]`; `CAP_SCHEMA` entries for both; `renderActors` partitions `actors` by `kind` into a **Cells** group and a **Fields** group; field cards render `D`/`dt`/`substeps`/`decay` number inputs and no size/adhesion controls.

- [ ] **Step 1: Write the failing tests** (string-level, matching `test_actors_studio_ui.py`)

```python
from pathlib import Path
HTML = (Path(__file__).resolve().parent.parent
        / "viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html").read_text()

def test_field_verbs_defined_and_in_schema():
    assert "FIELD_VERBS" in HTML
    for v in ("diffuses", "decays"):
        assert f'{v}:' in HTML or f'"{v}"' in HTML       # CAP_SCHEMA entry + verb list

def test_renderActors_branches_on_kind_with_fields_group():
    assert 'kind === "field"' in HTML or "kind==='field'" in HTML or 'a.kind' in HTML
    assert ">Fields<" in HTML or "Fields</" in HTML       # the Fields group label
    assert ">Cells<" in HTML or "Cells</" in HTML
```

- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_field_actors_studio.py -k "field_verbs or branches" -v` → FAIL.
- [ ] **Step 3: Implement** in `blueprint_studio.html`:
  - Add `const FIELD_VERBS = ["diffuses","decays"];` near `ACTOR_VERBS`, and `CAP_SCHEMA` entries: `diffuses` (params `D=<number> dt=<number> substeps=<int>`), `decays` (param `rate=<number>`), each with `d`/`p`/`e` like the others.
  - In `renderActors`, partition `actors` into `cells`/`fields` by `kind`; render a **Cells** group then a **Fields** group (each a labeled header + its cards + count). A field card reuses `.actor-card` but its body shows number inputs bound to the `diffuses`/`decays` caps (`D`, `dt`, `substeps`, `rate`) and **omits** size/adhesion. The capability-verb picker on a field card offers `FIELD_VERBS`; on a cell card, the existing cell verbs.
  - A field card's identity field edits `type_name` (the field name), same as a cell card edits its type.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_studio.py -k "field_verbs or branches" -v` → PASS.
- [ ] **Step 5: Existing studio-UI suite unchanged** — `pytest tests/test_actors_studio_ui.py -q` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(field-studio): Fields subsection + field-actor cards"`

---

### Task 3: Picker groups templates by kind; Add is kind-aware

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html` (`actorFetchCatalog`, `actorAdd`)
- Test: `tests/test_field_actors_studio.py` (add)

**Interfaces:**
- Consumes: `list_actors` summaries' `kind` (Task 1); field cards (Task 2).
- Produces: the actor picker renders `<optgroup label="Fields">` / `<optgroup label="Cells">`; **+ Add** on a field template pushes a `kind:"field"` card.

- [ ] **Step 1: Write the failing test**

```python
def test_picker_groups_by_kind():
    assert "optgroup" in HTML
    assert 'label="Fields"' in HTML and 'label="Cells"' in HTML
```

- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_field_actors_studio.py -k picker -v` → FAIL.
- [ ] **Step 3: Implement** — in `actorFetchCatalog`, build the `<select id="actor-pick">` options grouped into `<optgroup label="Cells">` and `<optgroup label="Fields">` by each summary's `kind`. `actorAdd` already loads the full actor via `/actors/{id}` (which returns `kind:"field"` for a field template), so the pushed card is kind-correct; verify it does not inject `size` for field actors.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_studio.py -k picker -v` → PASS.
- [ ] **Step 5: Existing studio-UI + plugin suites** — `pytest tests/test_actors_studio_ui.py tests/test_actors_plugin.py -q` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(field-studio): group template picker by kind"`

---

### Task 4: Field rename/delete cascade

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html` (`renameActorType`, `removeActorRefs`, `renameInBlueprint`)
- Test: `tests/test_field_actors_studio.py` (add)

**Interfaces:**
- Consumes: field cards (Task 2).
- Produces: a field rename rewrites every cell capability whose `field` param named the old field, plus the env field's `name` and per-type list entries; a field delete emits a diagnostic for any cell still naming it (warn + leave).

- [ ] **Step 1: Write the failing tests** (string-level — assert the implementing constructs)

```python
def test_field_rename_cascade_present():
    # a field-aware reference rewrite exists (cell caps' `field` param follows a field rename)
    assert "FIELD_REF" in HTML or '.field ===' in HTML or 'c.field' in HTML
    # the blueprint-side field rename already rewrites fields[].name (pre-existing) — keep it
    assert "fields" in HTML

def test_field_delete_warns_on_dangling_reference():
    assert "coupled by" in HTML or "still references" in HTML or "no field" in HTML
```

- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_field_actors_studio.py -k "cascade or dangling" -v` → FAIL.
- [ ] **Step 3: Implement** — add field-ref awareness: when a **field** card is renamed, update every actor capability where `c.field === old` to `c.field = new` (across the roster), and let the existing `renameInBlueprint` continue to rewrite `fields[].name`/per-type `type` (already present for cells; field `name` rewrite is new). On field **delete**, scan the cell roster for capabilities naming the deleted field and emit a `warning` diagnostic via `actorMsg` (leave the cell cap in place). Branch the existing cell-only `renameActorType`/`removeActorRefs` on `kind`.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_studio.py -k "cascade or dangling" -v` → PASS.
- [ ] **Step 5: Existing studio-UI suite** — `pytest tests/test_actors_studio_ui.py -q` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(field-studio): field rename/delete cascade"`

---

### Task 5: "authors" badge + "coupled by" line

**Files:**
- Modify: `viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html` (`renderActors` field card body)
- Test: `tests/test_field_actors_studio.py` (add)

**Interfaces:**
- Consumes: field cards (Task 2), the cell roster.
- Produces: a field card shows an "authors `<name>`" badge when `#bp` already defines a field of that name, and a read-only "coupled by: …" line listing cells that secrete/consume/chemotax it.

- [ ] **Step 1: Write the failing test**

```python
def test_field_card_shows_authors_badge_and_coupled_by():
    assert "authors" in HTML            # the override badge
    assert "coupled by" in HTML         # the derived coupling summary
```

- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_field_actors_studio.py -k authors -v` → FAIL.
- [ ] **Step 3: Implement** — in the field-card render: compute `coupledBy` by scanning `actors` (cells) for capabilities with `verb ∈ {secretes,consumes,chemotaxis}` and `field === thisFieldName`, render a muted "coupled by: M (secretes), NK (chemotaxis)" line; render an "authors `<name>`" badge when the current `#bp` YAML (parsed) has a `fields[]` entry with that name.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_field_actors_studio.py -k authors -v` → PASS.
- [ ] **Step 5: Full suite** — `pytest tests/ -q` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(field-studio): authors badge + coupled-by line on field cards"`

---

## Notes for the executor

- Tests: `PYTHONPATH=$(pwd) ~/code/viva-multicell-blueprint/.venv/bin/pytest …`, after confirming `python -c "import viva_multicell_blueprint, os; print(viva_multicell_blueprint.__file__)"` resolves inside this worktree.
- **Manual behavioral smoke (not automated):** after Task 5, open the running workbench Blueprint Studio (the actor-atlas workspace already serves it), add a field from the picker, edit `D`, press **Compile ↓**, and confirm the `fields:` block in `#bp` reflects it and a stability diagnostic appears for a bad `dt`. The repo's tests assert source constructs, not runtime — this smoke is the behavioral check before the PR.
- This branch is **stacked on `feat/field-actors`** (Piece 1, PR #19). Open the Piece 2 PR against `feat/field-actors` (or rebase onto `main` once Piece 1 merges).
