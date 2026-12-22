"""Lift a flat_v1 blueprint's cell roster into editable :class:`Actor`s — the
reverse of :func:`actors_to_blueprint`. The Studio prefills the Actors panel
from a 'Start from' blueprint so authoring edits the *real* roster and a
subsequent Compile round-trips the blueprint instead of replacing it.

One actor per declared ``cell_type`` (dormant recruitment pools and fate states
included, as minimal actors), so Compile reproduces the full roster. Capabilities
are read back from the blueprint: field per-type lists, kill/transition rules, and
``immune.types`` recruitment inflows. Everything the actor model does not own
(domain, fields, initial_state, systemic_ode, mechanics, other rule kinds) stays
in the environment and is preserved by Compile.
"""
from __future__ import annotations

import copy

from ..blueprint.v2 import normalize_to_flat
from .compile import LINEAGES, _FIELD_VERBS
from .model import Actor


def _slug(name: str) -> str:
    s = "".join(c if c.isalnum() else "_" for c in str(name)).strip("_").lower()
    return s or "actor"


def blueprint_to_actors(blueprint: dict | None) -> list[Actor]:
    bp = normalize_to_flat(blueprint or {})
    cell_types = [c for c in (bp.get("cell_types") or []) if isinstance(c, dict) and c.get("name")]
    names = {c["name"] for c in cell_types}

    # adhesion rows are symmetric -> {type: {other: strength}}
    adhesion: dict[str, dict] = {n: {} for n in names}
    for row in bp.get("adhesion") or []:
        a, b, s = row.get("a"), row.get("b"), row.get("strength")
        if a in adhesion:
            adhesion[a][b] = s
        if b in adhesion and b != a:
            adhesion[b][a] = s

    # immune inflow (``<lineage>_inflow`` -> active type) -> recruited lineage per type
    recruited: dict[str, str] = {}
    for key, active in ((bp.get("immune") or {}).get("types") or {}).items():
        if isinstance(key, str) and key.endswith("_inflow"):
            lineage = key[: -len("_inflow")]
            if lineage in LINEAGES:
                recruited[active] = lineage

    # field per-type lists -> capabilities, keyed by the list name back to its verb
    verb_of_list = {list_key: (verb, value_key) for verb, (list_key, value_key) in _FIELD_VERBS.items()}
    caps: dict[str, list] = {n: [] for n in names}
    for f in bp.get("fields") or []:
        fname = f.get("name")
        for list_key, (verb, value_key) in verb_of_list.items():
            for entry in f.get(list_key) or []:
                t = entry.get("type")
                if t in caps:
                    caps[t].append({"verb": verb, "field": fname, value_key: entry.get(value_key)})

    # kill -> kills; transition/allee/recovery -> becomes (density-dependent kinds
    # carry a `kind` tag). Other rule kinds (e.g. resistance) stay in the environment.
    for r in bp.get("rules") or []:
        if r.get("type") == "kill" and r.get("killer") in caps:
            caps[r["killer"]].append({"verb": "kills", "target": r.get("target"),
                                      "to": r.get("to"), "rate_expr": r.get("rate_expr")})
        elif r.get("type") in ("transition", "allee", "recovery") and r.get("from") in caps:
            cap = {"verb": "becomes", "to": r.get("to"), "rate_expr": r.get("rate_expr")}
            if r["type"] != "transition":
                cap["kind"] = r["type"]
            caps[r["from"]].append(cap)

    # resistance rules compute a per-cell scalar for every cell (no `from`): give every
    # cell the `senses` capability; compile dedups the identical ones into one rule.
    for r in bp.get("rules") or []:
        if r.get("type") == "resistance" and r.get("scalar"):
            for n in caps:
                caps[n].append({"verb": "senses", "scalar": r["scalar"],
                                "rate_expr": r.get("rate_expr")})

    # The single shared systemic_ode is lifted onto every recruited capability as
    # price_ode, so recruitment economics round-trips from the actors (compile dedups).
    sys_ode = bp.get("systemic_ode")

    actors: list[Actor] = []
    for ct in cell_types:
        n = ct["name"]
        cap_list = list(caps[n])
        if n in recruited:
            cap = {"verb": "recruited", "lineage": recruited[n]}
            if isinstance(sys_ode, dict):
                cap["price_ode"] = copy.deepcopy(sys_ode)
            cap_list.append(cap)
        actors.append(Actor(
            actor=_slug(n), type_name=n, size=ct.get("target_size"), label=n,
            mobile=ct.get("mobile"),
            adhesion={k: v for k, v in adhesion[n].items() if v is not None},
            capabilities=cap_list,
        ))

    # Lift each field definition into a field-actor (the reverse of _field_actor).
    for f in bp.get("fields") or []:
        name = f.get("name")
        if not name:
            continue
        dyn = f.get("dynamics") or {}
        actors.append(Actor(
            actor=_slug(name), type_name=name, kind="field", label=name,
            capabilities=[
                {"verb": "diffuses", "D": f.get("D", f.get("d")),
                 "dt": dyn.get("dt", 1.0), "substeps": int(dyn.get("substeps", 1))},
                {"verb": "decays", "rate": f.get("decay", 0.0)},
            ],
        ))
    return actors
