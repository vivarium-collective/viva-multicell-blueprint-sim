"""Plugin routes for the actor library + compiler (/actors, /compile).

Mirrors tests/test_blueprint_studio_plugin.py: plugin.py is loaded directly via
importlib (bypassing the heavy package __init__) and its router is mounted on a bare
FastAPI app.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("vivarium_workbench", reason="needs the workbench framework (.[workspace] extra)")
pytest.importorskip("fastapi", reason="plugin router needs FastAPI")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

PLUGIN_PY = Path(__file__).resolve().parent.parent / "viva_multicell_blueprint" / "plugin.py"
HEAVY = ("viva_multicell_blueprint.compile", "viva_multicell_blueprint.composites",
         "skimage", "tyssue")

ENV = {
    "domain": {"extent_um": [100, 100], "grid_resolution_um": 1},
    "fields": [{"name": "virus", "D": 1, "decay": 0.1}],
    "initial_state": {"cells": []},
}


def _load():
    spec = importlib.util.spec_from_file_location("bp_plugin_actors", PLUGIN_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _client():
    app = FastAPI()
    app.include_router(_load().router)
    return TestClient(app)


def test_plugin_module_is_import_light():
    before = {m for m in HEAVY if m in sys.modules}
    mod = _load()
    assert hasattr(mod, "BlueprintStudioPlugin")
    after = {m for m in HEAVY if m in sys.modules}
    assert after == before  # loading plugin.py pulled in no heavy module


def test_compile_route_returns_flat_yaml_and_diagnostics():
    body = {"actors": [{"actor": "h", "type_name": "H", "size": 25,
                        "capabilities": [{"verb": "becomes", "to": "I", "rate_expr": "beta"}]}],
            "environment": ENV}
    res = _client().post("/compile", json=body)
    assert res.status_code == 200, res.text
    out = res.json()
    assert "cell_types:" in out["yaml"] and isinstance(out["diagnostics"], list)


def test_lift_route_reverse_lifts_roster():
    bp = {"domain": {"extent_um": [20, 20], "grid_resolution_um": 1, "boundary": "noflux"},
          "cell_types": [{"name": "H", "target_size": 25}],
          "rules": [{"type": "transition", "from": "H", "to": "I", "rate_expr": "0.1"}]}
    res = _client().post("/lift", json={"blueprint": bp})
    assert res.status_code == 200, res.text
    lifted = res.json()["actors"]
    assert {a["type_name"] for a in lifted} == {"H"}
    assert {"verb": "becomes", "to": "I", "rate_expr": "0.1"} in lifted[0]["capabilities"]


def test_actors_route_lists_templates():
    res = _client().get("/actors")
    assert res.status_code == 200
    assert "phagocyte" in {t["actor"] for t in res.json()["templates"]}


def test_get_actor_returns_dict_and_404_when_missing():
    c = _client()
    ok = c.get("/actors/phagocyte")
    assert ok.status_code == 200 and ok.json()["actor"] == "phagocyte"
    assert c.get("/actors/no-such-actor").status_code == 404


@pytest.mark.parametrize("bad", ["..%2f..%2fx", "a%2fb", "a%5Cb", "..", "x..y"])
def test_save_route_rejects_path_traversal(bad, tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path))
    (tmp_path / "workspace.yaml").write_text("{}")
    body = {"actor": "ok", "type_name": "T", "size": 10}
    res = _client().post(f"/actors/{bad}", json=body)
    # 400 from our guard; 404 only when an encoded slash stops the router matching at all.
    assert res.status_code in (400, 404)
    assert not (tmp_path / "workspace" / "actors").exists()  # nothing written
    assert not list(tmp_path.parent.glob("x.yaml"))


def test_save_route_rejects_traversal_in_body_actor_id(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path))
    (tmp_path / "workspace.yaml").write_text("{}")
    res = _client().post("/actors/ok", json={"actor": "../../evil", "type_name": "T", "size": 1})
    assert res.status_code == 400
    assert not (tmp_path.parent / "evil.yaml").exists()


def test_save_route_writes_valid_actor(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path))
    (tmp_path / "workspace.yaml").write_text("{}")
    res = _client().post("/actors/mine", json={"actor": "mine", "type_name": "T", "size": 10})
    assert res.status_code == 200
    assert (tmp_path / "workspace" / "actors" / "mine.yaml").is_file()


def test_compile_route_malformed_body_is_400():
    res = _client().post("/compile", json={"actors": ["not-a-dict"], "environment": {}})
    assert res.status_code == 400
    assert "error" in res.json()
