"""Compile actors (cells described by capabilities) into a flat_v1 blueprint.

Merge semantics: ``domain``, field definitions, ``initial_state``, mechanics and
``systemic_ode`` are preserved from the environment; actor-owned content
(``cell_types``, ``adhesion``, ``rules`` and each field's per-type
``chemotaxis``/``secretion``/``uptake``) is replaced, so compiling is idempotent.
"""
from __future__ import annotations

import copy
from pathlib import Path
from dataclasses import dataclass, field

import yaml

from ..blueprint.schema import validate_blueprint
from ..blueprint.v2 import normalize_to_flat
from .model import Actor

MEDIUM = "medium"
# lineage -> engine active-type letter (the inflow key is f"{lineage}_inflow")
LINEAGES = {"macrophage": "M", "nk": "K", "cd8": "E"}
DEFAULT_PRICE_ODE = yaml.safe_load(
    (Path(__file__).parent / "templates" / "price_ode.default.yaml").read_text())["price_ode"]
_DEFAULT_POOL = {"count": 4, "margin": 2}
# verb -> (field list key, parameter holding the value)
_FIELD_VERBS = {
    "chemotaxis": ("chemotaxis", "strength"),
    "secretes": ("secretion", "rate"),
    "consumes": ("uptake", "rate"),
}
_FIELD_LISTS = tuple(k for k, _ in _FIELD_VERBS.values())
# Verbs a field-actor (kind="field") carries — its intrinsic PDE params.
_FIELD_ACTOR_VERBS = {"diffuses", "decays"}


def _field_actor(actor: "Actor", fields: dict, diags: list) -> None:
    """Author (or override) the blueprint ``fields:`` entry for a field-actor from its
    ``diffuses{D,dt,substeps}`` / ``decays{rate}`` capabilities. Preserves any existing
    per-type secretion/uptake/chemotaxis lists on an env field of the same name."""
    caps = {c.get("verb"): c for c in actor.capabilities}
    name = actor.type_name
    diff = caps.get("diffuses", {})
    entry = fields.get(name) or {}
    entry["name"] = name
    if "D" in diff:
        entry["D"] = diff["D"]
    entry["decay"] = caps.get("decays", {}).get("rate", 0.0)
    entry["dynamics"] = {"dt": diff.get("dt", 1.0), "substeps": int(diff.get("substeps", 1))}
    fields[name] = entry


def _field_stability_diags(field: dict, diags: list) -> None:
    """Compile-time echo of ``mechanism/fields.py::_check_stability`` (ndim=2) — emits a
    diagnostic instead of raising, so an unstable authored field is caught before a run."""
    name = field.get("name", "?")
    d = float(field.get("D", field.get("d", 0.0)))
    dyn = field.get("dynamics") or {}
    dt, substeps = float(dyn.get("dt", 1.0)), int(dyn.get("substeps", 1))
    if substeps * dt != 1.0:
        _diag(diags, "error", f"fields/{name}",
              f"field {name!r} substeps*dt must equal one MCS (got {substeps}*{dt}={substeps*dt})")
    if not (dt * d * 2 * 2 < 1.0):  # mirrors _check_stability: dt*D*2*ndim < 1 (ndim=2)
        _diag(diags, "error", f"fields/{name}",
              f"field {name!r} diffusion dt is unstable (D={d}, dt={dt}; needs 4*D*dt < 1)")


@dataclass
class CompileResult:
    blueprint: dict
    diagnostics: list[dict] = field(default_factory=list)


def _diag(diags: list, severity: str, path: str, message: str) -> None:
    diags.append({"severity": severity, "path": path, "message": message})


def _field_verb(actor: Actor, cap: dict, fields: dict, diags: list, idx: int) -> None:
    list_key, value_key = _FIELD_VERBS[cap["verb"]]
    name = cap.get("field")
    path = f"actors/{actor.actor}/capabilities/{idx}"
    if name not in fields:
        _diag(diags, "error", path, f"{cap['verb']} references unknown field {name!r}")
        return
    if value_key not in cap:
        _diag(diags, "error", path, f"{cap['verb']} on {name!r} needs {value_key!r}")
        return
    fields[name].setdefault(list_key, []).append({"type": actor.type_name, value_key: cap[value_key]})


# A `becomes` capability authors a state transition. Its optional ``kind`` selects
# the rule type: a plain ``transition``, or a density-dependent variant the engine
# knows (``allee`` = loss when under-dense, ``recovery`` = regrowth when over-dense).
# These were previously env-preserved rules; carrying them on the actor makes them
# derive from the cast instead of riding along from the environment.
_BECOMES_KINDS = ("transition", "allee", "recovery")


def _rule_verb(actor: Actor, cap: dict, rules: list, diags: list, idx: int) -> None:
    path = f"actors/{actor.actor}/capabilities/{idx}"
    missing = [k for k in (("target", "rate_expr") if cap["verb"] == "kills" else ("to", "rate_expr"))
               if k not in cap]
    if missing:
        _diag(diags, "error", path, f"{cap['verb']} missing {missing}")
        return
    if cap["verb"] == "kills":
        to = cap.get("to")
        if not to:
            to = "D"
            _diag(diags, "warning", path,
                  "kills: target state defaulted to 'D' (dead); declare `to` to make the "
                  "death target explicit")
        rules.append({"type": "kill", "killer": actor.type_name, "target": cap["target"],
                      "to": to, "rate_expr": cap["rate_expr"]})
    else:
        kind = cap.get("kind", "transition")
        if kind not in _BECOMES_KINDS:
            _diag(diags, "error", path,
                  f"becomes: unknown kind {kind!r} (expected one of {list(_BECOMES_KINDS)})")
            return
        rules.append({"type": kind, "from": actor.type_name, "to": cap["to"],
                      "rate_expr": cap["rate_expr"]})


def _senses_verb(actor: Actor, cap: dict, senses: dict, diags: list, idx: int) -> None:
    """A `senses` capability computes a per-cell scalar from fields (a 'resistance'
    rule: ``{scalar, rate_expr}``, no from/to). Every cell carries it; identical
    capabilities dedup into one rule, while two definitions of the same scalar are a
    conflict (an error), never a silent pick."""
    path = f"actors/{actor.actor}/capabilities/{idx}"
    missing = [k for k in ("scalar", "rate_expr") if k not in cap]
    if missing:
        _diag(diags, "error", path, f"senses missing {missing}")
        return
    scalar, rate_expr = cap["scalar"], cap["rate_expr"]
    prior = senses.get(scalar, "__absent__")
    if prior == "__absent__":
        senses[scalar] = {"rate_expr": rate_expr, "path": path}
    elif prior is None:
        return  # already conflicted and dropped
    elif prior["rate_expr"] != rate_expr:
        _diag(diags, "error", path,
              f"senses: scalar {scalar!r} defined two ways ({prior['rate_expr']!r} at "
              f"{prior['path']} vs {rate_expr!r}); dropped")
        senses[scalar] = None
    # identical duplicate -> dedup, nothing to do


def _recruit_price_ode(actor: Actor, cap: dict, acc: dict, diags: list, idx: int) -> None:
    """Collect an actor-authored systemic ``price_ode`` from a `recruited` capability.
    All recruited actors share one systemic_ode, so identical declarations dedup and a
    genuine disagreement is an error — never a silent pick."""
    po = cap.get("price_ode")
    if not po:
        return
    path = f"actors/{actor.actor}/capabilities/{idx}"
    if not isinstance(po, dict):
        _diag(diags, "error", path, "recruited: price_ode must be a mapping")
        return
    if acc["value"] is None:
        acc["value"], acc["path"] = po, path
    elif acc["value"] != po:
        _diag(diags, "error", path,
              f"recruited: price_ode declared two ways (vs {acc['path']}); dropped")
        acc["conflict"] = True


def _recruit_verb(actor: Actor, cap: dict, bp: dict, diags: list, idx: int) -> None:
    path = f"actors/{actor.actor}/capabilities/{idx}"
    lineage = cap.get("lineage")
    if lineage not in LINEAGES:
        _diag(diags, "error", path,
              f"recruited: unknown lineage {lineage!r} (expected one of {sorted(LINEAGES)})")
        return
    imm = bp.setdefault("immune", {}).setdefault("types", {})
    inflow_key = f"{lineage}_inflow"
    # Preserve-first: if the environment already wires this lineage's recruitment
    # (as a 'Start from' blueprint like Sego does), leave immune, the latent pool
    # and systemic_ode exactly as authored. Only scaffold when they are absent.
    if imm.get(inflow_key) == actor.type_name:
        return
    latent = cap.get("latent_pool") or {}
    pool = {**_DEFAULT_POOL, **latent}
    if "count" not in latent:
        _diag(diags, "warning", path,
              f"recruited: latent pool count defaulted to {_DEFAULT_POOL['count']}; declare "
              "latent_pool.count to make the reserve size explicit")
    init = bp.setdefault("initial_state", {})
    blocks = init.setdefault("extra_blocks", [])
    try:
        count = int(pool["count"])
        margin = float(pool["margin"])
        origin = [float(v) for v in pool["origin"]] if "origin" in pool else [margin, margin + 2.0 * len(blocks)]
        if count < 1 or len(origin) != 2:
            raise ValueError("count must be >= 1 and origin a 2-vector")
    except (TypeError, ValueError, KeyError) as e:
        _diag(diags, "error", path, f"recruited: bad latent_pool {cap.get('latent_pool')!r}: {e}")
        return
    imm[inflow_key] = actor.type_name
    blocks.append({"type": actor.type_name, "shape": [count, 1], "origin": origin,
                   "spacing": 1.0, "size": float(actor.size)})
    if not bp.get("systemic_ode"):
        bp["systemic_ode"] = {"model_ref": "price2015", "params": copy.deepcopy(DEFAULT_PRICE_ODE)}
        _diag(diags, "warning", path,
              "recruited: environment has no systemic_ode; Compile supplied the default price_ode params")


def _adhesion_rows(actors: list[Actor], type_names: list[str], diags: list) -> list[dict]:
    """Symmetric, de-duplicated adhesion table. Explicit entries beat ``default``;
    unequal reversed duplicates become an error diagnostic and the row is skipped."""
    table: dict[frozenset, tuple[str, str, float]] = {}
    explicit: set[frozenset] = set()

    def put(a: str, b: str, strength: float, is_explicit: bool, owner: str) -> None:
        key = frozenset((a, b))
        if key in table:
            # explicit entries run first, so a later default never overrides one (silent);
            # explicit-vs-explicit and default-vs-default disagreements are conflicts.
            if table[key][2] != strength and is_explicit == (key in explicit):
                _diag(diags, "error", "adhesion",
                      f"conflicting adhesion for {sorted(key)}: {table[key][2]} vs {strength} (actor {owner!r})")
            return
        table[key] = (a, b, strength)
        if is_explicit:
            explicit.add(key)

    for is_explicit in (True, False):
        for actor in actors:
            me = actor.type_name
            for target, strength in actor.adhesion.items():
                if (target == "default") == is_explicit:
                    continue
                if target == "default":
                    for other in type_names:
                        if other != me:
                            put(me, other, strength, False, actor.actor)
                    continue
                other = me if target == "self" else MEDIUM if target == "medium" else target
                if other != MEDIUM and other not in type_names:
                    # The partner type is not in the roster (e.g. the author deleted it).
                    # Adhesion to a type that no longer exists is meaningless — drop the
                    # row with a warning rather than blocking the whole compile.
                    _diag(diags, "warning", "adhesion",
                          f"actor {actor.actor!r} adhesion references type {other!r} which no actor defines; dropped")
                    continue
                put(me, other, strength, True, actor.actor)
    return [{"a": a, "b": b, "strength": st} for a, b, st in table.values()]


def _placed_types(initial_state: dict) -> set[str]:
    types: set[str] = set()
    for c in initial_state.get("cells") or []:
        types.add(c.get("type"))
    for blk in [initial_state.get("block"), initial_state.get("infected_seed"),
                *(initial_state.get("extra_blocks") or [])]:
        if isinstance(blk, dict):
            types.add(blk.get("type"))
    types.discard(None)
    return types


def _prune_type_from_initial_state(init: dict, t: str) -> None:
    """Remove every placement of type ``t`` from ``initial_state`` in place."""
    if init.get("cells"):
        init["cells"] = [c for c in init["cells"] if c.get("type") != t]
        if not init["cells"]:
            del init["cells"]
    if isinstance(init.get("block"), dict) and init["block"].get("type") == t:
        del init["block"]
    if isinstance(init.get("infected_seed"), dict) and init["infected_seed"].get("type") == t:
        del init["infected_seed"]
    if init.get("extra_blocks"):
        init["extra_blocks"] = [b for b in init["extra_blocks"] if b.get("type") != t]
        if not init["extra_blocks"]:
            del init["extra_blocks"]


def actors_to_blueprint(actors: list[Actor], environment: dict | None = None) -> CompileResult:
    bp = copy.deepcopy(normalize_to_flat(environment or {}))
    diags: list[dict] = []

    # Fields are first-class actors (kind="field"); cells are everything else.
    cells = [a for a in actors if a.kind != "field"]
    field_actors = [a for a in actors if a.kind == "field"]

    type_names: list[str] = []
    for a in cells:
        if a.type_name in type_names:
            _diag(diags, "error", f"actors/{a.actor}", f"duplicate type_name {a.type_name!r}")
        else:
            type_names.append(a.type_name)

    fields = {f["name"]: f for f in bp.get("fields") or []}
    for f in fields.values():
        for k in _FIELD_LISTS:
            f.pop(k, None)

    # Author/override field PDE params from field-actors (env fields with no field-actor
    # are preserved). Duplicate field-actors for one name are an error, last-wins.
    authored_fields: set[str] = set()
    for a in field_actors:
        if a.type_name in authored_fields:
            _diag(diags, "error", f"actors/{a.actor}",
                  f"duplicate field type_name {a.type_name!r}")
        authored_fields.add(a.type_name)
        _field_actor(a, fields, diags)   # last-wins: a later duplicate overwrites

    # Author the shared systemic_ode from the recruited capabilities' price_ode BEFORE
    # the main loop, so recruitment economics derives from the actors and _recruit_verb
    # sees systemic_ode already present (and skips the DEFAULT_PRICE_ODE injection).
    price_ode_acc: dict = {"value": None, "path": None, "conflict": False}
    for a in cells:
        for i, cap in enumerate(a.capabilities):
            if cap.get("verb") == "recruited":
                _recruit_price_ode(a, cap, price_ode_acc, diags, i)
    if price_ode_acc["value"] is not None and not price_ode_acc["conflict"]:
        bp["systemic_ode"] = copy.deepcopy(price_ode_acc["value"])

    cell_types, rules = [], []
    senses: dict[str, dict | None] = {}
    for a in cells:
        ct = {"name": a.type_name, "target_size": a.size}
        if a.mobile is not None:
            ct["mobile"] = a.mobile
        cell_types.append(ct)
        for i, cap in enumerate(a.capabilities):
            verb = cap.get("verb")
            if verb in _FIELD_VERBS:
                _field_verb(a, cap, fields, diags, i)
            elif verb in ("kills", "becomes"):
                _rule_verb(a, cap, rules, diags, i)
            elif verb == "senses":
                _senses_verb(a, cap, senses, diags, i)
            elif verb == "recruited":
                _recruit_verb(a, cap, bp, diags, i)
            else:
                _diag(diags, "error", f"actors/{a.actor}/capabilities/{i}", f"unknown verb {verb!r}")

    # Emit one 'resistance' rule per sensed scalar (deduped across cells); lead the
    # generated block with them so per-cell scalars are defined before the rate_exprs
    # (allee/recovery) that read them — matching the authored-blueprint ordering.
    resistance_rules = [{"type": "resistance", "scalar": s, "rate_expr": v["rate_expr"]}
                        for s, v in senses.items() if v is not None]
    rules = resistance_rules + rules

    bp["cell_types"] = cell_types
    bp["adhesion"] = _adhesion_rows(cells, type_names, diags)
    # Regenerate every rule type the capabilities authored (always kill/transition,
    # plus allee/recovery via becomes+kind and resistance via senses); preserve from
    # the environment only rule types no actor owns.
    authored_types = {r.get("type") for r in rules} | {"kill", "transition"}
    preserved_rules = [r for r in (bp.get("rules") or []) if r.get("type") not in authored_types]
    # Reconcile PRESERVED rules (allee/recovery/resistance/…) against the roster: drop
    # one that references a type no actor defines, so deleting a cell type can't leave a
    # dangling preserved rule behind. Generated kill/transition rules come from
    # capabilities (already pruned when an actor is deleted) and may legitimately target
    # a type outside a minimal roster, so they are not filtered here.
    active = set(type_names)
    kept_preserved: list[dict] = []
    for r in preserved_rules:
        stale = sorted({r[k] for k in ("from", "to", "target", "killer")
                        if k in r and r[k] not in active and r[k] != MEDIUM})
        if stale:
            _diag(diags, "warning", "rules",
                  f"{r.get('type')} rule references type(s) {stale} which no actor defines; dropped")
        else:
            kept_preserved.append(r)
    bp["rules"] = kept_preserved + rules
    if not bp["adhesion"]:
        del bp["adhesion"]
    if not bp["rules"]:
        del bp["rules"]
    if fields:
        for name in fields:
            if name not in authored_fields:
                _diag(diags, "warning", f"fields/{name}",
                      f"field {name!r}: no field-actor authors it; its PDE is preserved from "
                      "the environment (not actor-derived)")
        bp["fields"] = list(fields.values())

    # Reconcile recruitment with the roster: an ``<lineage>_inflow`` whose target
    # type is no longer an actor is stale — drop it, and drop the matching
    # fresh-scaffold latent pool (typed as that active type). Environment pools
    # typed distinctly (e.g. Sego's ``CD8_latent``) are untouched.
    imm = bp.get("immune")
    if isinstance(imm, dict) and isinstance(imm.get("types"), dict):
        active = set(type_names)
        for key in [k for k in imm["types"] if isinstance(k, str) and k.endswith("_inflow")]:
            stale_type = imm["types"][key]
            if stale_type not in active:
                del imm["types"][key]
                init = bp.get("initial_state")
                if isinstance(init, dict) and init.get("extra_blocks"):
                    init["extra_blocks"] = [b for b in init["extra_blocks"] if b.get("type") != stale_type]
                    if not init["extra_blocks"]:
                        del init["extra_blocks"]
        if not imm["types"]:
            del imm["types"]
        if not imm:
            del bp["immune"]

    # Reconcile the preserved initial_state with the roster: drop any placement of a
    # type no actor defines (e.g. the author deleted that cell type) with a warning,
    # rather than failing the compile.
    init = bp.get("initial_state")
    if isinstance(init, dict):
        for t in sorted(_placed_types(init) - set(type_names)):
            _prune_type_from_initial_state(init, t)
            _diag(diags, "warning", "initial_state",
                  f"initial_state placed type {t!r} which no actor defines; dropped it")

    # Stability is checked only for fields a field-actor AUTHORED; env-preserved fields
    # compile exactly as before (back-compat), even with toy/unchecked params.
    for f in bp.get("fields") or []:
        if f.get("name") in authored_fields:
            _field_stability_diags(f, diags)

    diags.extend(validate_blueprint(bp))
    return CompileResult(bp, diags)


def actors_to_composite(actors: list[Actor], environment: dict | None = None,
                        backend: str = "cpm", options=None) -> "tuple[dict, list]":
    """actors (cells + fields) -> blueprint -> the full executable process-bigraph composite.

    The single home the Studio and the atlas figures call for "the full correct process
    bigraph". Reuses the one ``compile()`` path; heavy engine imports are lazy so the
    import-light surface (plugin.py) stays light. Returns ``(composite_document, diagnostics)``.
    """
    result = actors_to_blueprint(actors, environment)
    from ..compile import compile as _compile          # lazy: engine stack
    from ..composites.sego import _load_blueprint       # dict -> canonical Blueprint
    composite = _compile(_load_blueprint(result.blueprint), backend=backend, options=options)
    return composite, result.diagnostics
