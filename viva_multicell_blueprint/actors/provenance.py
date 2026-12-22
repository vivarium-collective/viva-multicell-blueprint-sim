"""Provenance audit for the actor→blueprint compile.

The final model must be a **pure function of the actors and how they are
composed** — nothing in it may be an assumption of its own. This module makes that
checkable: :func:`assumption_surface` compiles a cast and classifies every section
of the resulting blueprint by where it came from.

Provenance classes:

* ``actor``          — derived from an actor's capability / field / adhesion.
* ``composition``    — ``domain`` + ``initial_state``: the world the actors are
                       placed under ("how they're composed"). Not an assumption.
* ``substrate``      — the mechanics backend's installed form. Irreducibly shared.
* ``environment``    — biological dynamics **preserved from the env blueprint**,
                       authored by no actor. **On the assumption surface.**
* ``compile_default``— values **injected by the compiler** (``DEFAULT_PRICE_ODE``,
                       ``_DEFAULT_POOL``…). **On the assumption surface.**

The *assumption surface* is the ``environment`` + ``compile_default`` items; the
model is *pure* iff that surface is empty. Pure blueprint-level analysis (no engine
import), so it stays on the import-light surface the Studio plugin relies on.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..blueprint.v2 import normalize_to_flat
from .compile import actors_to_blueprint
from .model import Actor

ACTOR = "actor"
COMPOSITION = "composition"
SUBSTRATE = "substrate"
ENVIRONMENT = "environment"
COMPILE_DEFAULT = "compile_default"

# The classes that count as the model's own (non-actor) assumptions.
_SURFACE = (ENVIRONMENT, COMPILE_DEFAULT)


def _authored_rule_types(actors: list[Actor]) -> set[str]:
    """Rule types the cast authors: kills -> kill, becomes -> its kind (transition,
    allee, recovery). A rule of any other type is preserved from the environment."""
    types: set[str] = set()
    for a in actors:
        for c in a.capabilities or []:
            verb = (c or {}).get("verb")
            if verb == "kills":
                types.add("kill")
            elif verb == "becomes":
                types.add((c or {}).get("kind", "transition"))
            elif verb == "senses":
                types.add("resistance")
    return types


@dataclass
class ProvItem:
    """One section of the compiled blueprint and where it came from."""
    path: str                 # e.g. "rules[2]:allee", "fields/virus", "systemic_ode"
    provenance: str           # one of the class constants above
    detail: str = ""


@dataclass
class AssumptionSurface:
    items: list[ProvItem]
    diagnostics: list[dict] = field(default_factory=list)

    @property
    def surface(self) -> list[ProvItem]:
        """The items that are the model's own assumptions (not actor-derived)."""
        return [i for i in self.items if i.provenance in _SURFACE]

    @property
    def is_pure(self) -> bool:
        """True iff every emitted value traces to an actor, the composition, or the
        substrate — i.e. the assumption surface is empty."""
        return not self.surface

    def by_provenance(self) -> dict[str, list[ProvItem]]:
        out: dict[str, list[ProvItem]] = {}
        for i in self.items:
            out.setdefault(i.provenance, []).append(i)
        return out

    def to_diagnostics(self) -> list[dict]:
        """The surface, in the compiler's ``{severity, path, message}`` diagnostic
        shape, so the Studio / compile pipeline can surface it. ``compile_default``
        (the compiler invented a value) is a warning; ``environment`` (a value rode
        along from the env) is info."""
        sev = {ENVIRONMENT: "info", COMPILE_DEFAULT: "warning"}
        return [{"severity": sev.get(i.provenance, "info"), "path": i.path,
                 "message": f"assumption surface ({i.provenance}): {i.detail}"}
                for i in self.surface]


def assumption_surface(actors: list[Actor], environment: dict | None = None) -> AssumptionSurface:
    """Compile ``actors`` against ``environment`` and classify every section of the
    resulting blueprint by provenance. See the module docstring for the classes."""
    result = actors_to_blueprint(actors, environment)
    bp = result.blueprint
    env = normalize_to_flat(environment or {})

    field_actor_names = {a.type_name for a in actors if getattr(a, "kind", "cell") == "field"}
    authored_rule_types = _authored_rule_types(actors)
    has_recruit = any((c or {}).get("verb") == "recruited"
                      for a in actors for c in (a.capabilities or []))

    items: list[ProvItem] = []

    # cell_types + adhesion — always actor-derived (replaced on every compile).
    for ct in bp.get("cell_types") or []:
        items.append(ProvItem(f"cell_types/{ct.get('name')}", ACTOR,
                              "cell type + target size from the actor"))
    if bp.get("adhesion"):
        items.append(ProvItem("adhesion", ACTOR, "fused from the actors' adhesion maps"))

    # rules — a type the cast authors (kill, transition, allee/recovery via
    # becomes+kind) is actor-derived; every other type is env-preserved.
    for idx, r in enumerate(bp.get("rules") or []):
        rtype = r.get("type")
        if rtype in authored_rule_types:
            items.append(ProvItem(f"rules[{idx}]:{rtype}", ACTOR,
                                  "authored by a kills/becomes capability"))
        else:
            items.append(ProvItem(f"rules[{idx}]:{rtype}", ENVIRONMENT,
                                  f"'{rtype}' dynamics preserved from the environment — "
                                  "no actor capability authors it"))

    # fields — actor-derived iff a field-actor authors the field's PDE; otherwise the
    # field's existence + PDE params are preserved from the environment.
    for f in bp.get("fields") or []:
        name = f.get("name")
        if name in field_actor_names:
            items.append(ProvItem(f"fields/{name}", ACTOR,
                                  "PDE (D/decay/dynamics) authored by a field-actor"))
        else:
            items.append(ProvItem(f"fields/{name}", ENVIRONMENT,
                                  "field PDE preserved from the environment — "
                                  "no field-actor authors it"))

    # systemic_ode — recruitment economics. Actor-derived when a recruited capability
    # carries price_ode; else preserved from the env, or injected by the compiler as
    # DEFAULT_PRICE_ODE when the env has none but an actor recruits.
    cast_price_ode = any((c or {}).get("verb") == "recruited" and (c or {}).get("price_ode")
                         for a in actors for c in (a.capabilities or []))
    if bp.get("systemic_ode"):
        if cast_price_ode:
            items.append(ProvItem("systemic_ode", ACTOR,
                                  "recruitment economics authored by a recruited capability's price_ode"))
        elif env.get("systemic_ode"):
            items.append(ProvItem("systemic_ode", ENVIRONMENT,
                                  "recruitment economics preserved from the environment"))
        else:
            items.append(ProvItem("systemic_ode", COMPILE_DEFAULT,
                                  "price_ode params injected by compile (DEFAULT_PRICE_ODE)"))

    # immune — a '<lineage>_inflow' matching a recruited capability is actor-scaffolded;
    # any other immune wiring is preserved from the environment.
    imm = bp.get("immune")
    types = imm.get("types") if isinstance(imm, dict) else None
    if isinstance(types, dict):
        for key in types:
            if isinstance(key, str) and key.endswith("_inflow") and has_recruit:
                items.append(ProvItem(f"immune/types/{key}", ACTOR,
                                      "recruitment inflow scaffolded by a 'recruited' capability"))
            else:
                items.append(ProvItem(f"immune/types/{key}", ENVIRONMENT,
                                      "immune wiring preserved from the environment"))

    # composition — the world the actors are placed under (legitimate, not an assumption).
    if bp.get("domain"):
        items.append(ProvItem("domain", COMPOSITION,
                              "the shared world the actors are placed under"))
    if bp.get("initial_state"):
        items.append(ProvItem("initial_state", COMPOSITION,
                              "where the actors are placed (the composition)"))

    # mechanics_mapping — the explicit substrate config. It mixes two provenances:
    # the model constants the rate_exprs reference (`const`/`rules_const`) are shared
    # COMPOSITION constants (declared once, like the domain); every other key is a
    # SUBSTRATE knob (backend physics / type-mapping). Enumerate them rather than
    # reporting one opaque blob, so the installed physics is explicit and auditable.
    mm = bp.get("mechanics_mapping")
    if isinstance(mm, dict):
        for key in sorted(mm):
            if key in ("const", "rules_const"):
                n = len(mm[key]) if isinstance(mm[key], dict) else 0
                items.append(ProvItem(f"mechanics_mapping/{key}", COMPOSITION,
                                      f"{n} shared model constants the rate_exprs reference"))
            elif key in ("types", "vertex", "vertex_overlay_types"):
                items.append(ProvItem(f"mechanics_mapping/{key}", SUBSTRATE,
                                      "substrate type-mapping (how actors bind to the backend)"))
            else:
                items.append(ProvItem(f"mechanics_mapping/{key}", SUBSTRATE,
                                      "declared substrate knob (pinned in mechanics_mapping)"))
    # the installed mechanics backend itself (the substrate form).
    if mm or bp.get("mechanics"):
        items.append(ProvItem("mechanics", SUBSTRATE,
                              "the installed mechanics substrate (backend form)"))

    return AssumptionSurface(items=items, diagnostics=result.diagnostics)
