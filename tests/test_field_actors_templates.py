"""Task 5 — shipped field-actor templates (virus/ifn/chemokine/il10)."""
import pytest

from viva_multicell_blueprint.actors.library import load_actor


@pytest.mark.parametrize("name,D,decay,dt,substeps", [
    ("virus", 0.17882616694562153, 0.00028612186711299444, 0.2, 5),
    ("ifn", 7.793793725154791, 0.07793793725154792, 0.025, 40),
    ("chemokine", 15.60770650326941, 0.006243082601307764, 0.0125, 80),
    ("il10", 4.900981940788802, 0.001960392776315521, 0.04, 25),
])
def test_field_templates_load(name, D, decay, dt, substeps):
    a = load_actor(name)
    assert a.kind == "field" and a.type_name == name
    caps = {c["verb"]: c for c in a.capabilities}
    assert caps["diffuses"]["D"] == D and caps["diffuses"]["dt"] == dt
    assert caps["diffuses"]["substeps"] == substeps
    assert caps["decays"]["rate"] == decay
