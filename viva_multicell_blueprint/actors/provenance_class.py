"""Provenance classifier π for the actor → blueprint assumption surface (spec §5.4).

``classify_blueprint`` maps each emitted blueprint element (addressed by a stable
path, e.g. ``rules/3``, ``fields/virus/pde``, ``initial_state``,
``immune/types/macrophage_inflow``) to one of five provenance classes:

- ``actor``          — regenerated from an actor's capabilities (cell types, the
  kill/transition rules a verb authors, adhesion, a field a field-actor fills,
  the ``*_inflow`` a ``recruited`` verb wires);
- ``composition``    — the shared scaffold the composition owns (initial state,
  spatial domain, blueprint version);
- ``substrate``      — the mechanics backend and its knobs;
- ``environment``    — biology preserved from the environment the actors compose
  onto, which no actor in the cast authors (preserved rules such as
  resistance/allee/recovery, fields with no field-actor, an env ``systemic_ode``,
  the preserved immune knobs);
- ``compile_default``— a value the compiler *injects* when neither an actor nor
  the environment supplies it (a default ``systemic_ode``/``price_ode``, a
  fresh-scaffold latent pool).

Provenance follows the **filler**, not the declarer: an environment may declare a
field, but if a field-actor fills its PDE the element is ``actor``; if nothing in
the cast fills it, the environment is the filler and it is ``environment``.

``assumption_surface`` is the ``environment``/``compile_default`` part — Σ, what
the model leans on but does not itself author.
"""
from __future__ import annotations

from ..blueprint.v2 import normalize_to_flat
from .model import Actor

ACTOR = "actor"
COMPOSITION = "composition"
SUBSTRATE = "substrate"
ENVIRONMENT = "environment"
COMPILE_DEFAULT = "compile_default"

# Rule types the actor roster regenerates from capabilities; every other rule
# type in the compiled blueprint is preserved from the environment.
_ACTOR_RULE_TYPES = ("kill", "transition")


def classify_blueprint(
    actors: list[Actor], environment: dict, blueprint: dict
) -> dict[str, str]:
    """Class each element of ``blueprint`` by its provenance (spec §5.4).

    Mirrors ``actors_to_blueprint``'s preserve-first-vs-regenerate merge: an
    element is ``actor`` when the compiler regenerates it from a capability,
    ``environment`` when it is carried over from ``environment`` unauthored,
    ``compile_default`` when the compiler injects it with no env or actor source,
    and ``composition``/``substrate`` for the shared scaffold and mechanics.
    """
    env = normalize_to_flat(environment or {})
    cells = [a for a in actors if getattr(a, "kind", "cell") != "field"]
    field_actors = [a for a in actors if getattr(a, "kind", "cell") == "field"]
    authored_fields = {a.type_name for a in field_actors}
    active_types = {a.type_name for a in cells}

    cls: dict[str, str] = {}

    # Composed document scaffold.
    if "blueprint_version" in blueprint:
        cls["blueprint_version"] = COMPOSITION
    if "domain" in blueprint:
        cls["domain"] = COMPOSITION

    # Mechanics backend + knobs.
    for key in ("mechanics", "mechanics_mapping"):
        if key in blueprint:
            cls[key] = SUBSTRATE

    # Cell types + adhesion are regenerated from the actor cells.
    for i, _ct in enumerate(blueprint.get("cell_types") or []):
        cls[f"cell_types/{i}"] = ACTOR
    for i, _row in enumerate(blueprint.get("adhesion") or []):
        cls[f"adhesion/{i}"] = ACTOR

    # Rules: the compiler regenerates kill/transition from capabilities (actor);
    # every other rule in the compiled output is preserved (environment).
    for i, rule in enumerate(blueprint.get("rules") or []):
        cls[f"rules/{i}"] = (
            ACTOR if rule.get("type") in _ACTOR_RULE_TYPES else ENVIRONMENT
        )

    # Fields: a field-actor fills its PDE (actor); otherwise it is env-preserved.
    for field in blueprint.get("fields") or []:
        name = field.get("name")
        klass = ACTOR if name in authored_fields else ENVIRONMENT
        cls[f"fields/{name}"] = klass
        cls[f"fields/{name}/pde"] = klass

    # Immune: preserved env knobs (environment); recruit-authored *_inflow (actor);
    # anything injected without an env source (compile_default).
    imm = blueprint.get("immune")
    env_imm = env.get("immune") if isinstance(env.get("immune"), dict) else {}
    if isinstance(imm, dict):
        for key, val in imm.items():
            if key == "types" and isinstance(val, dict):
                env_types = (
                    env_imm.get("types")
                    if isinstance(env_imm.get("types"), dict)
                    else {}
                )
                for tkey in val:
                    if tkey in env_types:
                        cls[f"immune/types/{tkey}"] = ENVIRONMENT
                    elif isinstance(tkey, str) and tkey.endswith("_inflow"):
                        cls[f"immune/types/{tkey}"] = ACTOR
                    else:
                        cls[f"immune/types/{tkey}"] = COMPILE_DEFAULT
            else:
                cls[f"immune/{key}"] = ENVIRONMENT if key in env_imm else COMPILE_DEFAULT

    # Systemic/price ODEs: preserved from env (environment) vs injected (compile_default).
    for key in ("systemic_ode", "price_ode"):
        if key in blueprint:
            cls[key] = ENVIRONMENT if key in env else COMPILE_DEFAULT

    # Initial state is the composition's shared starting state. A fresh-scaffold
    # latent pool (an extra_block typed as an active cell type, absent from the
    # env's own initial_state) is a compiler injection.
    init = blueprint.get("initial_state")
    if isinstance(init, dict):
        cls["initial_state"] = COMPOSITION
        env_init = (
            env.get("initial_state") if isinstance(env.get("initial_state"), dict) else {}
        )
        env_blocks = env_init.get("extra_blocks") or []
        for j, block in enumerate(init.get("extra_blocks") or []):
            if block not in env_blocks and block.get("type") in active_types:
                cls[f"initial_state/extra_blocks/{j}"] = COMPILE_DEFAULT

    return cls


def assumption_surface(classified: dict[str, str]) -> list[str]:
    """Σ — the paths the model leans on but does not author (env + compile defaults)."""
    return sorted(
        path for path, klass in classified.items() if klass in (ENVIRONMENT, COMPILE_DEFAULT)
    )
