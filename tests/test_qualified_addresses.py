"""Every process address the package emits is the qualified ``local:<module>.<Class>`` form.

compose-api admits a process only by that form (a short name such as ``local:CPMBackend`` is
"ambiguous across packages" and refused at submission), so a document this package compiles must
carry qualified addresses to run on the service. The proposition: for every composite generator and
every compile path, each ``address`` is qualified AND names a Process/Step the interpreter can
import, so the address is live rather than merely well-formed.
"""
import importlib
import importlib.metadata
import re

import pytest
from process_bigraph import Process, Step

import viva_multicell_blueprint.composites  # noqa: F401  (registers the generators)
from viva_multicell_blueprint._workspace import workspace_root
from viva_multicell_blueprint.blueprint.model import Blueprint
from viva_multicell_blueprint.compile import compile as compile_blueprint

QUALIFIED = re.compile(r"^local:[A-Za-z_]\w*(\.[A-Za-z_]\w*)+$")

CELLS = [{"id": 1, "type": "A", "centroid": [1.0, 1.0], "size": 1.0},
         {"id": 2, "type": "B", "centroid": [3.0, 1.0], "size": 1.0}]
SUB = {"A": {"module": "test_linear", "model": {"x0": 1.0}, "params": {"rate": 1.0},
             "coupling": {"inputs": {}, "outputs": {}}, "division": "copy", "seed": 3}}


def _blueprint():
    return Blueprint(
        domain={"extent_um": [10, 10], "grid_resolution_um": 1.0},
        cell_types=[{"name": "A"}, {"name": "B"}],
        initial_state={"cells": CELLS},
        adhesion=[{"a": "A", "b": "B", "strength": 1.0}],
        fields=[{"name": "f", "D": 1.0}],
        rules=[{"type": "kill", "rate_expr": "0.1"}],
        subcellular=SUB,
    )


def _addresses(node):
    """Every ``address`` string anywhere in a document."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "address" and isinstance(value, str):
                yield value
            else:
                yield from _addresses(value)
    elif isinstance(node, list):
        for item in node:
            yield from _addresses(item)


def _resolves_to_link(address):
    """The address names a Process/Step in the module that DEFINES it. A re-exported path
    (``...backends.CPMBackend``) imports fine but is not the key discovery registers
    (``cls.__module__ + "." + cls.__name__``), nor a module root compose-api can match."""
    module, _, name = address.removeprefix("local:").rpartition(".")
    cls = getattr(importlib.import_module(module), name)
    return isinstance(cls, type) and issubclass(cls, (Process, Step)) and cls.__module__ == module


def _check(address):
    assert QUALIFIED.match(address), f"{address!r} is not local:<module>.<Class>"
    assert _resolves_to_link(address), f"{address!r} does not name a Process/Step in its defining module"


@pytest.mark.parametrize("backend", ["cpm", "vertex", "munk"])
def test_compiled_document_addresses_are_qualified(backend):
    found = list(_addresses(compile_blueprint(_blueprint(), backend=backend)))
    assert found, "the compiled document names no process"
    for address in found:
        _check(address)


def _valid_blueprint():
    """A blueprint that passes the schema the composite builders validate against."""
    return Blueprint(
        domain={"extent_um": [12, 12], "grid_resolution_um": 1.0},
        cell_types=[{"name": "A", "target_size": 4.0}, {"name": "B", "target_size": 4.0}],
        initial_state={"cells": [{"id": 1, "type": "A", "centroid": [3.0, 3.0], "size": 4.0},
                                 {"id": 2, "type": "B", "centroid": [8.0, 3.0], "size": 4.0}]},
        adhesion=[{"a": "A", "b": "B", "strength": 1.0}],
        fields=[{"name": "f", "D": 1.0, "decay": 0.1}],
    )


def _state_builders():
    from viva_multicell_blueprint.composites.divergence_compare import divergence_compare_state
    from viva_multicell_blueprint.composites.fateful_consensus import fateful_consensus_state
    from viva_multicell_blueprint.composites.particle_consensus import particle_consensus_state
    from viva_multicell_blueprint.composites.tri_coupled import tri_coupled_state
    return [tri_coupled_state, divergence_compare_state, fateful_consensus_state, particle_consensus_state]


@pytest.mark.parametrize("build", _state_builders(), ids=lambda f: f.__name__)
def test_state_builder_addresses_are_qualified(build, tmp_path):
    """These generators default to a workspace blueprint file, so the generator test below skips
    them without a workspace; the builders take any blueprint, so they are checked here regardless."""
    path = tmp_path / "blueprint.yaml"
    _valid_blueprint().dump(path)
    found = list(_addresses(build(str(path))))
    assert found, f"{build.__name__} names no process"
    for address in found:
        _check(address)


@pytest.mark.parametrize("backend", ["cpm", "vertex", "munk"])
def test_workspace_core_registers_every_emitted_address(backend, tmp_path):
    """build_core() (the editable-install / workbench path, where discovery registers nothing) resolves
    each qualified address a document names: register_workspace_processes keys classes by
    ``<module>.<Class>`` as well as by short name."""
    from viva_multicell_blueprint.core import build_core

    registry = build_core().link_registry
    for address in _addresses(compile_blueprint(_blueprint(), backend=backend)):
        assert address.removeprefix("local:") in registry, f"{address!r} is not in the core's link registry"
    path = tmp_path / "blueprint.yaml"
    _valid_blueprint().dump(path)
    for build in _state_builders():
        for address in _addresses(build(str(path))):
            assert address.removeprefix("local:") in registry, f"{address!r} is not in the core's link registry"


@pytest.mark.parametrize("name", sorted(viva_multicell_blueprint.composites.__all__))
def test_composite_generator_addresses_are_qualified(name):
    try:
        document = getattr(viva_multicell_blueprint.composites, name)()
    except (FileNotFoundError, ValueError):
        # A generator's default blueprint is a file of the investigation workspace
        # (resolved through $WORKSPACE_DIR); without one the generator cannot build.
        if (workspace_root() / "workspace.yaml").is_file():
            raise
        pytest.skip("needs the investigation workspace: set WORKSPACE_DIR")
    found = list(_addresses(document))
    assert found, f"{name} names no process"
    for address in found:
        _check(address)


def test_distribution_is_discoverable_as_a_process_library():
    """A qualified address resolves on the service by bigraph-schema's discovery, which registers a
    distribution's classes (as ``<module>.<Class>``) only when the distribution itself requires
    bigraph-schema; process-bigraph alone does not count. Without the declaration a non-editable
    install registers none of this package's classes and every qualified address is unresolvable."""
    from bigraph_schema.package.discover import is_process_library

    assert is_process_library(importlib.metadata.distribution("viva-multicell-blueprint-sim"))
