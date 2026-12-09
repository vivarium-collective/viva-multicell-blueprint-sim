"""HaltStep: per-step stopping criteria for a run (slab engine).

Sego et al. 2022 Sec. 3: replicas run for at most two weeks and stop early on a
*determined lethal* outcome (no uninfected or infected epithelial cell left -- the
source's ``SimDataSteppable`` death criterion) or an *assumed non-lethal* outcome (no
infected cell and total extracellular virus below 0.001). Criteria are blueprint
expressions over ``env``-style scalars: the count inputs ``H``/``I``/``D`` and the
field totals (``total['virus']`` etc. are exposed as ``env['total_virus']``).

Output ``halt``: ``{"stop": 0|1, "reason": <criterion index + 1 or 0>}``; the run
driver stops on ``stop``. Process-bigraph has no in-graph termination, so the
criterion is evaluated here and enforced by the driver.
"""
from __future__ import annotations

from process_bigraph import Step

from .vexpr import VContext, compile_vexpr


class HaltStep(Step):
    config_schema = {
        "criteria": {"_type": "list[node]", "_default": []},   # [{name, when, after_mcs?}]
    }

    def initialize(self, config):
        self._crit = [(c.get("name", f"c{i}"), compile_vexpr(c["when"]), int(c.get("after_mcs", 0)))
                      for i, c in enumerate(config.get("criteria") or [])]
        self._t = 0

    def inputs(self):
        return {"H": "float", "I": "float", "field_totals": "map[float]", "env": "map[float]"}

    def outputs(self):
        return {"halt": "overwrite[map[float]]"}

    def update(self, inputs):
        env = {k: float(v) for k, v in (inputs.get("env") or {}).items()}
        env["H"] = float(inputs.get("H") or 0.0)
        env["I"] = float(inputs.get("I") or 0.0)
        for k, v in (inputs.get("field_totals") or {}).items():
            env[f"total_{k}"] = float(v)
        t = env.get("t_mcs", 0.0)
        for i, (name, expr, after) in enumerate(self._crit):
            if t >= after and expr.scalar(VContext(n=1, env=env)) != 0:
                return {"halt": {"stop": 1.0, "reason": float(i + 1), "t_mcs": t}}
        return {"halt": {"stop": 0.0, "reason": 0.0, "t_mcs": t}}
