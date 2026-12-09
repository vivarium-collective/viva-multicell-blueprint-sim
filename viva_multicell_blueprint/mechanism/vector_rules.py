"""VectorRulesProcess: the slab engine's ordered stochastic rule chain, vectorized.

Same semantics as :class:`.rules.RulesProcess` (spec section 7) -- rules run in
declared order; ``resistance`` rules write a per-cell scalar read by later rules; each
fate rule is matched against the cell's type at the START of the step; a cell takes at
most one fate per step (first rule that fires wins); a rate becomes a probability as
``Pr = 1 - exp(-rate)`` (the Sego/CC3D ``ul_rate_to_prob``) -- but evaluated over all
eligible cells at once with :mod:`.vexpr`, reading the backend's compact
``cell_table`` (owner-id-indexed arrays) instead of per-cell dict maps.

Expression tables: ``field['f']`` = the cell's mean of field ``f`` over its own voxels
(``cell_means`` from SlabFieldProcess, CC3D ``amountSeenByCell/volume``);
``neighbors.shared_surface['T']`` = face-contact area with type ``T`` (CC3D
NeighborTracker common surface area); ``size`` = volume; ``scalar[...]``; ``ode[...]``
(systemic model values); ``env[...]`` (published scalars, e.g. nearby immune counts);
``const[...]``.

Rule kinds: ``resistance`` {scalar, types?, rate_expr} and fate kinds ``transition |
kill | allee | recovery | death`` {from (or target), to, rate_expr, skip_if?}.
``skip_if`` is an optional expression; cells where it is non-zero are not eligible
(e.g. the source's ``if cell_resist == 1: continue``).
"""
from __future__ import annotations

import numpy as np
from process_bigraph import Process

from .vexpr import VContext, compile_vexpr

_FATE = {"transition", "kill", "allee", "recovery", "death"}


class VectorRulesProcess(Process):
    config_schema = {
        "rules": {"_type": "list[node]", "_default": []},
        "const": {"_type": "map[float]", "_default": {}},
        "seed": {"_type": "integer", "_default": 0},
    }

    def initialize(self, config):
        self._rng = np.random.default_rng(int(config.get("seed", 0)))
        self._const = {k: float(v) for k, v in (config.get("const") or {}).items()}
        self._rules = []
        for i, r in enumerate(config.get("rules") or []):
            kind = r.get("kind") or r.get("type")
            if kind != "resistance" and kind not in _FATE:
                raise ValueError(f"rule[{i}]: unknown kind {kind!r}")
            src = r.get("from", r.get("target"))
            if kind in _FATE and src is None:
                raise ValueError(f"rule[{i}] ({kind}): needs 'from'")
            self._rules.append({
                "kind": kind, "src": src, "to": r.get("to", "D"),
                "expr": compile_vexpr(r["rate_expr"]),
                "skip": compile_vexpr(r["skip_if"]) if r.get("skip_if") else None,
                "scalar": r.get("scalar", "resist"), "types": r.get("types"),
            })

    def inputs(self):
        return {"cell_table": "node", "cell_means": "node",
                "ode_state": "map[float]", "env": "map[float]"}

    def outputs(self):
        # cell_scalars: {name: array indexed like cell_table ids} (resistance etc.),
        # consumed by SlabFieldProcess (gated secretion) and the hybrid immune ODE.
        return {"fates": "overwrite[map[string]]", "cell_scalars": "overwrite[node]"}

    def update(self, inputs, interval=1):
        tab = inputs.get("cell_table") or {}
        ids = list(tab["ids"] if tab.get("ids") is not None else [])
        if not ids:
            return {"fates": {}, "cell_scalars": {}}
        n = len(ids)
        types = np.asarray(tab["types"], dtype=object)
        alive = np.asarray(tab.get("alive", np.ones(n, bool)), dtype=bool)
        vol = np.asarray(tab.get("vol", np.ones(n)), dtype=float)
        surf = {k: np.asarray(v, dtype=float) for k, v in (tab.get("surface") or {}).items()}
        means_in = inputs.get("cell_means") or {}
        means = {}
        for k, v in means_in.items():
            arr = np.zeros(n)
            v = np.asarray(v, dtype=float)
            arr[: min(n, v.size)] = v[: min(n, v.size)]
            means[k] = arr
        ode = {k: float(v) for k, v in (inputs.get("ode_state") or {}).items()}
        env = {k: float(v) for k, v in (inputs.get("env") or {}).items()}
        scal: dict = {}

        def ctx(idx):
            return VContext(n=len(idx), size=vol[idx],
                            field={k: v[idx] for k, v in means.items()},
                            scalar={k: v[idx] for k, v in scal.items()},
                            shared_surface={k: v[idx] for k, v in surf.items()},
                            ode=ode, env=env, const=self._const)

        start = types.copy()
        fated = np.zeros(n, dtype=bool)
        fate_to = np.empty(n, dtype=object)
        valid = alive & np.array([i is not None for i in ids])
        for rule in self._rules:
            if rule["kind"] == "resistance":
                elig = valid.copy()
                if rule["types"] is not None:
                    elig &= np.isin(start, list(rule["types"]))
                idx = np.flatnonzero(elig)
                arr = scal.setdefault(rule["scalar"], np.zeros(n))
                if idx.size:
                    arr[idx] = rule["expr"](ctx(idx))
                continue
            elig = valid & (start == rule["src"]) & ~fated
            idx = np.flatnonzero(elig)
            if idx.size == 0:
                continue
            if rule["skip"] is not None:
                keep = rule["skip"](ctx(idx)) == 0
                idx = idx[keep]
                if idx.size == 0:
                    continue
            rate = np.maximum(np.nan_to_num(rule["expr"](ctx(idx)), nan=0.0, posinf=1e300), 0.0)
            draw = self._rng.random(idx.size)
            fire = draw < -np.expm1(-rate)
            hit = idx[fire]
            fated[hit] = True
            fate_to[hit] = rule["to"]

        fates = {str(ids[i]): str(fate_to[i]) for i in np.flatnonzero(fated)}
        return {"fates": fates, "cell_scalars": {k: v.copy() for k, v in scal.items()}}
