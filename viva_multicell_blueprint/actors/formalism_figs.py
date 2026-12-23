"""Curated graph_dict builders for the actor → process-bigraph formalism figures.

Each builder returns a graph_dict in the shape bigraph-viz's ``get_graphviz_fig`` /
``plot_rewrite`` consume — ``{'state_nodes': [...], 'process_nodes': [...]}`` with
node specs ``{'name', 'path', 'value', 'type'}`` augmented by the formalism node
markers ``site: True`` (an open hole □ — a name the fragment references but does
not bind) and ``template: True`` (a compiler-injected placeholder). The dicts are
curated — they draw the holes/templates/rewrites as formal objects, not a dump of
the whole composite tree. Rendering is the generator's job (Task 3); these are
pure functions over the real ``Actor``s / compiled blueprint / provenance π.
"""
from __future__ import annotations

import re

from .compile import actors_to_blueprint
from .model import Actor
from .provenance_class import COMPILE_DEFAULT, ENVIRONMENT, classify_blueprint

# field['virus'] / field["virus"] references inside a rate_expr.
_FIELD_REF = re.compile(r"field\[['\"]([^'\"]+)['\"]\]")

# adhesion partner keys that are not a concrete partner type.
_ADHESION_SELFLIKE = {"self", "default", "medium"}


def _state(name, path=None, *, value=None, type_=None, **extra) -> dict:
    node = {
        "name": name,
        "path": tuple(path) if path is not None else (name,),
        "value": value,
        "type": type_,
    }
    node.update(extra)
    return node


def _hole(ref: str) -> dict:
    """An open site □_<ref> — a name the fragment references but does not bind."""
    return _state(f"\u25a1_{ref}", path=(ref,), site=True)


def _referenced_names(actor: Actor) -> list[str]:
    """Names an actor references but does not itself author, in first-seen order.

    Per spec §5.3: field verbs and rate_expr ``field['x']`` reference a field; a
    ``kills``/``becomes`` references a partner/target state type (and the default
    ``D``); ``recruited`` references a lineage; adhesion references a partner type.
    """
    refs: list[str] = []

    def add(name):
        if name and name not in refs:
            refs.append(name)

    for cap in actor.capabilities:
        verb = cap.get("verb")
        if cap.get("field"):
            add(cap["field"])
        if verb == "kills":
            add(cap.get("target"))
            add(cap.get("to") or "D")
        elif verb == "becomes":
            add(cap.get("to"))
        elif verb == "recruited" and cap.get("lineage"):
            add(cap["lineage"])
        for field_name in _FIELD_REF.findall(cap.get("rate_expr", "") or ""):
            add(field_name)

    for partner in getattr(actor, "adhesion", {}) or {}:
        if partner not in _ADHESION_SELFLIKE:
            add(partner)

    return refs


def actor_open_bigraph(actor: Actor) -> dict:
    """A single actor as a parametric open bigraph: its bound type + its open holes."""
    bound = actor.type_name
    state_nodes = [_state(bound, path=(bound,), type_="cell")]
    for ref in _referenced_names(actor):
        if ref != bound:
            state_nodes.append(_hole(ref))
    return {"state_nodes": state_nodes, "process_nodes": []}


def composition_before(actors: list[Actor], environment: dict) -> dict:
    """The composed cast as an open bigraph, with the holes no actor fills still open.

    A name any actor in the cast binds is drawn as a bound node; a name only the
    environment (or a compiler default) fills stays an open site — the visible,
    not-yet-filled assumption surface before composition closes it.
    """
    cells = [a for a in actors if getattr(a, "kind", "cell") != "field"]
    bound_names = {a.type_name for a in actors}

    state_nodes = [_state(a.type_name, path=(a.type_name,), type_="cell") for a in cells]
    seen = set(bound_names)
    for actor in actors:
        for ref in _referenced_names(actor):
            if ref not in seen:
                seen.add(ref)
                state_nodes.append(_hole(ref))
    return {"state_nodes": state_nodes, "process_nodes": []}


def composite_after(actors: list[Actor], environment: dict) -> dict:
    """The closed executable composite curated from the real compiled blueprint.

    Every hole is filled, so there are no site nodes — the cell types and fields
    are bound state nodes and the rules are bound process nodes.
    """
    bp = actors_to_blueprint(actors, environment).blueprint
    state_nodes = [
        _state(ct["name"], path=("cell_types", ct["name"]), type_="cell")
        for ct in bp.get("cell_types") or []
    ]
    state_nodes += [
        _state(f["name"], path=("fields", f["name"]), type_="field")
        for f in bp.get("fields") or []
    ]
    process_nodes = [
        {"name": r.get("type"), "path": ("rules", i)}
        for i, r in enumerate(bp.get("rules") or [])
    ]
    return {"state_nodes": state_nodes, "process_nodes": process_nodes}


def verb_rewrite(actor: Actor, capability: dict) -> tuple[dict, dict, str]:
    """A capability as a redex ⇒ reactum pair (left, right, label) for ``plot_rewrite``."""
    verb = capability.get("verb")
    tau = actor.type_name

    def side(names):
        return {
            "state_nodes": [_state(n, path=(n,), type_="cell") for n in names],
            "process_nodes": [],
        }

    if verb == "becomes":
        return side([tau]), side([capability.get("to") or "\u03c3"]), "becomes"
    if verb == "kills":
        target = capability.get("target") or "\u03c3"
        return side([tau, target]), side([tau, capability.get("to") or "D"]), "kills"
    # Other verbs (chemotaxis, recruited, …) have no cell-state rewrite; draw identity.
    return side([tau]), side([tau]), verb or "\u21d2"


def _sigma_leaf(parts: list[str], bp: dict) -> str:
    """A readable label for a blueprint element (the path leaf is what renders).

    Index-addressed elements (``cell_types/0``, ``rules/2``) would otherwise draw
    as a bare integer; resolve them to the cell-type name / rule type, and name a
    field's PDE after its field so it reads as a distinct Σ element.
    """
    # A space in a label makes graphviz position each word as its own text run
    # (a stray "pde"/"2" in the SVG), so joiners here are space-free.
    head = parts[0]
    try:
        if head == "cell_types":
            return str(bp["cell_types"][int(parts[1])].get("name", parts[-1]))
        if head == "rules":
            return str(bp["rules"][int(parts[1])].get("type", parts[-1]))
        if head == "adhesion":
            adh = bp["adhesion"][int(parts[1])]
            return f"{adh.get('a', '?')}/{adh.get('b', '?')}"
        if head == "fields" and parts[-1] == "pde":
            return f"{parts[1]}/pde"
    except (ValueError, IndexError, KeyError, TypeError):
        pass
    return parts[-1]


def sigma_panel(actors: list[Actor], environment: dict) -> dict:
    """The "after" graph with each element styled by its provenance π — a drawing of Σ.

    Environment-preserved elements are open sites (□, the env fills the hole);
    compiler-injected defaults are template placeholders; actor/composition/
    substrate elements are bound. Σ is exactly the marked part, and every element
    is drawn — a field and its PDE are two sites — so the drawn surface matches |Σ|.
    """
    bp = actors_to_blueprint(actors, environment).blueprint
    cls = classify_blueprint(actors, environment, bp)

    state_nodes = []
    used: set[tuple] = set()
    for path, klass in sorted(cls.items()):
        parts = path.split("/")
        leaf = _sigma_leaf(parts, bp)
        # keep a field's PDE a sibling of the field (under `fields`), not nested in it.
        prefix = ("fields",) if (parts[0] == "fields" and parts[-1] == "pde") else tuple(parts[:-1])
        npath = prefix + (leaf,)
        if npath in used:  # distinct nodes for repeated types (e.g. two kill rules)
            npath = prefix + (f"{leaf}/{parts[-1]}",)
        used.add(npath)
        node = _state(npath[-1], path=npath)
        if klass == ENVIRONMENT:
            node["site"] = True
        elif klass == COMPILE_DEFAULT:
            node["template"] = True
        state_nodes.append(node)
    return {"state_nodes": state_nodes, "process_nodes": []}
