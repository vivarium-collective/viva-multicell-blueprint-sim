"""Actor library: shipped starter templates + a workspace-local store."""
from __future__ import annotations

from pathlib import Path

import yaml

from viva_multicell_blueprint._workspace import workspace_root
from .model import Actor

TEMPLATES_DIR = Path(__file__).parent / "templates"


def actors_dir() -> Path:
    return workspace_root() / "workspace" / "actors"


def _read_actors(directory: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not directory.is_dir():
        return out
    for p in sorted(directory.glob("*.yaml")):
        try:
            d = yaml.safe_load(p.read_text())
        except (yaml.YAMLError, OSError, UnicodeDecodeError):
            continue  # one unreadable/malformed file must not hide the rest
        if isinstance(d, dict) and "actor" in d:
            out[d["actor"]] = d
    return out


def _summary(d: dict, source: str) -> dict:
    return {"actor": d["actor"], "label": d.get("label", ""),
            "type_name": d.get("type_name", ""), "kind": d.get("kind", "cell"),
            "source": source}


def list_actors() -> dict:
    return {
        "templates": [_summary(d, "template") for d in _read_actors(TEMPLATES_DIR).values()],
        "library": [_summary(d, "library") for d in _read_actors(actors_dir()).values()],
    }


def load_actor(actor_id: str) -> Actor:
    for directory in (actors_dir(), TEMPLATES_DIR):  # library wins on id clash
        d = _read_actors(directory).get(actor_id)
        if d is not None:
            return Actor.from_dict(d)
    raise KeyError(f"actor {actor_id!r} not found in library or templates")


def save_actor(actor: Actor) -> Path:
    d = actors_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{actor.actor}.yaml"
    path.write_text(yaml.safe_dump(actor.to_dict(), sort_keys=False))
    return path
