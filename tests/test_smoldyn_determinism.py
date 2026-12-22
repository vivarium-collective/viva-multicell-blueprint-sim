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


# The two call sites, exercised without Smoldyn: step_cell is replaced by a recorder, so these run in CI (which does
# not install the `particles` extra) and show the seed each path hands to Smoldyn.
_CELLS = {"1": {"poly": [[0, 0], [9, 0], [9, 9]], "parts": []}, "2": {"poly": [[0, 0], [9, 0], [9, 9]], "parts": []},
          "cell-3": {"poly": [[0, 0], [9, 0], [9, 9]], "parts": []}}

_RUNNER_SEEDS_SCRIPT = """
import json
from viva_multicell_blueprint.particles import smoldyn_cell
from viva_multicell_blueprint.particles.runner import SmoldynRunner
seeds = []
smoldyn_cell.smoldyn_available = lambda: True
smoldyn_cell.step_cell = lambda poly, parts, seed, spec=None: (seeds.append(seed), parts)[1]
runner = SmoldynRunner(spec=None)
assert runner.mode == "inproc"
for step in (0, 3):
    runner.step(%(cells)r, step)
print("SEEDS" + json.dumps(seeds))
""" % {"cells": _CELLS}

_WORKER_SEEDS_SCRIPT = """
import importlib.util, json, runpy, sys
from pathlib import Path
import viva_multicell_blueprint.particles as particles
folder = Path(particles.__file__).parent
spec = importlib.util.spec_from_file_location("smoldyn_cell", folder / "smoldyn_cell.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
seeds = []
module.step_cell = lambda poly, parts, seed, spec=None: (seeds.append(seed), parts)[1]
sys.modules["smoldyn_cell"] = module           # the worker imports the stepper flat: it gets this one
runpy.run_path(str(folder / "worker.py"), run_name="__main__")
sys.stderr.write("SEEDS" + json.dumps(seeds))
"""


def _run(script: str, hashseed: str, stdin: str = "") -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONHASHSEED": hashseed}
    return subprocess.run([sys.executable, "-c", script], input=stdin, capture_output=True, text=True, env=env, check=True)  # noqa: S603


def _seeds(done: subprocess.CompletedProcess) -> list[int]:
    line = next(ln for ln in (done.stdout + done.stderr).splitlines() if ln.startswith("SEEDS"))
    return json.loads(line[len("SEEDS"):])


def _expected(steps) -> list[int]:
    return [cell_seed(step, cid) for step in steps for cid in _CELLS]


def test_the_seed_is_a_function_of_the_step_and_the_cell_id_alone():
    assert cell_seed(0, "1") == cell_seed(0, "1")
    assert cell_seed(1, "1") != cell_seed(0, "1")
    assert cell_seed(0, "1") != cell_seed(0, "2")
    assert cell_seed(0, 1) == cell_seed(0, "1")                         # an id is a string in a document either way


def test_the_seed_is_the_same_in_every_process():
    seen = {_run(_SEED_SCRIPT, h).stdout for h in ("0", "1", "2", "random")}
    assert len(seen) == 1, "cell_seed depends on the process's string hash"
    assert json.loads(seen.pop())[0] == cell_seed(0, "1")


def test_smoldyn_steps_the_same_particles_in_every_process():
    pytest.importorskip("smoldyn", reason="needs the Smoldyn engine (the `particles` extra)")
    # Smoldyn writes its own progress lines to stdout; only the ROWS line is the result.
    runs = {h: next(ln for ln in _run(_STEP_SCRIPT, h).stdout.splitlines() if ln.startswith("ROWS")) for h in ("1", "2", "3")}
    assert len(set(runs.values())) == 1, "the same cells and particles stepped differently under different hash seeds"


def test_the_in_process_runner_seeds_each_cell_with_cell_seed_in_every_process():
    runs = {h: _seeds(_run(_RUNNER_SEEDS_SCRIPT, h)) for h in ("1", "2", "random")}
    assert all(seeds == _expected((0, 3)) for seeds in runs.values()), runs


def test_the_subprocess_worker_seeds_each_cell_with_cell_seed_in_every_process():
    requests = "".join(json.dumps({"cmd": "step", "step": step, "spec": None, "cells": _CELLS}) + "\n" for step in (0, 3))
    runs = {h: _seeds(_run(_WORKER_SEEDS_SCRIPT, h, requests + '{"cmd": "quit"}\n')) for h in ("1", "2", "random")}
    assert all(seeds == _expected((0, 3)) for seeds in runs.values()), runs
