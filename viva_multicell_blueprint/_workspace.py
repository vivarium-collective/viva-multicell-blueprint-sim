"""Locate the investigation workspace at runtime (post simulator/workspace split).

This package used to live *inside* the investigation workspace repo, so modules
reached workspace files (``workspace/blueprints/*.yaml``, ``workspace/scenes/*``,
the ``.pbg/schemas`` dir, …) with ``Path(__file__).resolve().parents[2]``. Since
the simulator was split into its own distribution, the package is installed in
``site-packages`` and ``__file__`` no longer sits above the workspace — those
reaches resolve to the wrong place.

Resolve the workspace from the runtime *working directory* instead, which is the
investigation repo root when the dashboard, a study run, or the test suite runs:

* honor ``$WORKSPACE_DIR`` when it points at a dir holding ``workspace.yaml``;
* else walk up from the current working directory looking for ``workspace.yaml``;
* else fall back to the current working directory.

Package-INTERNAL data (schemas, fixtures shipped in the wheel) must NOT use this
helper — those are resolved relative to ``__file__`` and ship with the package.
"""
from __future__ import annotations

import os
from pathlib import Path


def workspace_root() -> Path:
    """Return the investigation workspace root (the dir that holds workspace.yaml).

    Best-effort and cwd-anchored; never raises. Falls back to the current
    working directory when no ``workspace.yaml`` is found, so a caller that joins
    ``"workspace"`` onto it still produces a sensible (if absent) path rather than
    pointing into site-packages.
    """
    env = os.environ.get("WORKSPACE_DIR")
    if env:
        p = Path(env).expanduser().resolve()
        if (p / "workspace.yaml").is_file():
            return p
    start = Path.cwd().resolve()
    for d in (start, *start.parents):
        if (d / "workspace.yaml").is_file():
            return d
    return start


def assets_dir() -> Path:
    """Where renderers write their HTML/GIF output: ``<workspace>/workspace/reports/assets``."""
    return workspace_root() / "workspace" / "reports" / "assets"


def assets_path(configured: object, default_name: str) -> Path:
    """The file a renderer may write, always under :func:`assets_dir`.

    A renderer's output path comes from its config, which for a submitted document is the
    submitter's. A path that resolves inside the assets directory is kept (the Studio writes
    to ``_studio_runs/``); anything else, an absolute path elsewhere or one that climbs out
    with ``..``, is reduced to its file name under the assets directory, so no document can
    make a renderer write, or create directories, outside it. The returned path is the
    resolved one, so a symlink inside the directory cannot lead a write out of it either.
    """
    root = assets_dir().resolve()
    name = Path(str(configured)) if configured else Path(default_name)
    try:
        rel = name.resolve().relative_to(root)
    except (ValueError, OSError, RuntimeError):   # outside the directory, or not a usable path at all
        rel = Path(safe_asset_name(name.name, Path(default_name).name))
    parts = [p for p in rel.parts if p not in ("", ".", "..")] or [Path(default_name).name]
    target = root.joinpath(*parts)
    try:
        resolved = target.resolve()
    except (OSError, RuntimeError) as exc:         # a symlink loop
        raise ValueError(f"unusable output path {target}") from exc
    if not resolved.is_relative_to(root):          # a symlink planted inside the directory points out of it
        raise ValueError(f"output path {target} leaves {root}")
    return resolved


def safe_asset_name(name: object, default: str) -> str:
    """A bare file stem from a config value (no separators, no leading dots), else ``default``."""
    import re

    base = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(str(name)).name).strip("._")
    return (base or default)[:120]


def blueprint_file(text: object) -> Path | None:
    """The blueprint file a config value names, or ``None`` when it is inline YAML.

    A blueprint config may be inline YAML or a path. A string that is long, has a line break, or cannot be
    a file name is YAML, and asking the filesystem about it must not raise.
    """
    value = str(text)
    if len(value) >= 512 or "\n" in value:
        return None
    try:
        path = Path(value)
        return path if path.is_file() else None
    except (OSError, ValueError):
        return None
