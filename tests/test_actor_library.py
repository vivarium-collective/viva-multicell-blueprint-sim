from viva_multicell_blueprint.actors import Actor, library
from viva_multicell_blueprint.actors.library import list_actors, load_actor, save_actor


def test_templates_load_and_validate():
    tpls = list_actors()["templates"]
    ids = {t["actor"] for t in tpls}
    assert {"phagocyte", "epithelium", "cytotoxic_lymphocyte"} <= ids
    assert "price_ode" not in ids and all(t["actor"] for t in tpls)
    for t in tpls:
        assert isinstance(load_actor(t["actor"]), Actor)


def test_save_then_load_round_trips(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "workspace_root", lambda: tmp_path)
    a = Actor.from_dict({"actor": "myM", "type_name": "M", "size": 25})
    p = save_actor(a)
    assert p.exists()
    assert load_actor("myM").to_dict() == a.to_dict()
    assert [s["actor"] for s in list_actors()["library"]] == ["myM"]


def test_library_overrides_template_on_id_clash(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "workspace_root", lambda: tmp_path)
    save_actor(Actor.from_dict({"actor": "phagocyte", "type_name": "M", "size": 99}))
    assert load_actor("phagocyte").size == 99


def test_malformed_library_file_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "workspace_root", lambda: tmp_path)
    save_actor(Actor.from_dict({"actor": "good", "type_name": "G", "size": 10}))
    (library.actors_dir() / "bad.yaml").write_text("actor: [unclosed\n  : : {")
    assert [s["actor"] for s in list_actors()["library"]] == ["good"]
