"""Smoldyn particle stepping is reproducible: the same document gives the same particles in every process.

The seed used to be ``hash(cell_id)``; Python randomizes string hashes per process (PYTHONHASHSEED), so a submitted
document ran differently each time and could not pass a determinism check.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from viva_multicell_blueprint.particles.smoldyn_cell import cell_seed

_SEED_SCRIPT = (
    "import json; from viva_multicell_blueprint.particles.smoldyn_cell import cell_seed;"
    "print(json.dumps([cell_seed(s, c) for s in (0, 1, 7) for c in ('1', '2', 'cell-3', 'a:b')]))"
)

_STEP_SCRIPT = """
import json
from viva_multicell_blueprint.particles import SmoldynRunner
poly = [[0, 0], [12, 0], [12, 10], [0, 10]]
parts = [["A" if i % 2 == 0 else "B", 1.0 + (i * 0.37) % 10, 1.0 + (i * 0.71) % 8] for i in range(40)]
runner = SmoldynRunner(spec=None)
assert runner.available(), runner.mode
out = {"c1": {"poly": poly, "parts": parts}, "c2": {"poly": poly, "parts": parts}}
for step in range(4):
    out = {k: {"poly": poly, "parts": v} for k, v in runner.step(out, step).items()}
print("ROWS" + json.dumps({k: v["parts"] for k, v in out.items()}))
"""


def _run(script: str, hashseed: str) -> str:
    env = {**os.environ, "PYTHONHASHSEED": hashseed}
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, check=True)  # noqa: S603
    return done.stdout


def test_the_seed_is_a_function_of_the_step_and_the_cell_id_alone():
    assert cell_seed(0, "1") == cell_seed(0, "1")
    assert cell_seed(1, "1") != cell_seed(0, "1")
    assert cell_seed(0, "1") != cell_seed(0, "2")
    assert cell_seed(0, 1) == cell_seed(0, "1")                         # an id is a string in a document either way


def test_the_seed_is_the_same_in_every_process():
    seen = {_run(_SEED_SCRIPT, h) for h in ("0", "1", "2", "random")}
    assert len(seen) == 1, "cell_seed depends on the process's string hash"
    assert json.loads(seen.pop())[0] == cell_seed(0, "1")


def test_smoldyn_steps_the_same_particles_in_every_process():
    pytest.importorskip("smoldyn", reason="needs the Smoldyn engine (the `particles` extra)")
    # Smoldyn writes its own progress lines to stdout; only the ROWS line is the result.
    runs = {h: next(ln for ln in _run(_STEP_SCRIPT, h).splitlines() if ln.startswith("ROWS")) for h in ("1", "2", "3")}
    assert len(set(runs.values())) == 1, "the same cells and particles stepped differently under different hash seeds"
