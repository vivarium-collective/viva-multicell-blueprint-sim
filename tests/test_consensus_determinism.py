"""The consensus and drift metrics sum over cells in a fixed order, so they are the same in every Python process.

``consensus_spread`` and ``cpm_vs_coupled_drift`` are means over the cells the inputs share. They iterated a ``set`` of
string ids, whose order changes with every process (PYTHONHASHSEED), so the floating-point sum, and the last digit of the
result, differed run to run. ``TriConsensusStep`` built its consensus map in the same set order.
"""
import os
import subprocess
import sys

_SCRIPT = """
import json, math, random
from viva_multicell_blueprint.core import build_core
from viva_multicell_blueprint.mechanism.divergence_render import DivergenceMetricsStep
from viva_multicell_blueprint.mechanism.tri_consensus import TriConsensusStep, TriMetricsStep

rng = random.Random(7)
ids = [f"cell_{i}" for i in range(40)]
def pos(): return {i: [rng.uniform(0, 50), rng.uniform(0, 50)] for i in ids}
core = build_core()
metrics, drift_step, consensus = TriMetricsStep({}, core=core), DivergenceMetricsStep({}, core=core), TriConsensusStep({}, core=core)
spreads, drifts, orders = [], [], []
# many position sets: reordering a sum changes its last digit only some of the time, so one set could pass by luck
for _ in range(30):
    cpm, vertex, munk = pos(), pos(), pos()
    spreads.append(repr(metrics.update({"cpm_positions": cpm, "vertex_positions": vertex,
                                        "munk_positions": munk})["consensus_spread"]))
    drifts.append(repr(drift_step.update({"solo_cpm_positions": cpm, "tri_cpm_positions": vertex})["cpm_vs_coupled_drift"]))
    orders.append(list(consensus.update({"cpm_positions": cpm, "vertex_positions": vertex,
                                         "munk_positions": munk})["nudge"]))
print("RESULT" + json.dumps({"spread": spreads, "drift": drifts, "order": orders}))
"""


def _run(hashseed):
    env = {**os.environ, "PYTHONHASHSEED": hashseed}
    done = subprocess.run([sys.executable, "-c", _SCRIPT], capture_output=True, text=True, env=env, check=True)  # noqa: S603
    return next(line for line in done.stdout.splitlines() if line.startswith("RESULT"))


def test_metrics_and_consensus_are_the_same_in_every_process():
    runs = {h: _run(h) for h in ("1", "2", "3", "4", "random")}
    assert len(set(runs.values())) == 1, runs
