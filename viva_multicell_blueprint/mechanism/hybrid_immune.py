"""HybridImmuneODEProcess: a systemic Antimony ODE coupled to the spatial tissue, with
ODE-driven immune recruitment (the slab engine's immune compartment).

Mirrors the Sego et al. 2022 CC3D ``ImmuneModelSteppable`` one-for-one (the source
calls ``__update_spatial_data`` -> ``rr.timestep()`` -> ``update_populations`` once per
MCS):

1. **spatial -> ODE.** Count variables are overwritten from the tissue: epithelial
   counts (``H``, ``I``, ``DH``), immune counts as ``local + nearby`` (``M``, ``K``,
   ``E``; nearby = the integrated well-mixed surrogate ``X_nb`` + the overcrowding
   queue), field totals (``V``, ``F``, ``C``, ``L`` = ``totalFieldIntegral/dim.z``),
   and the resistance-weighted infected load ``B_ei``/``G_ki`` (``sum(resist over
   infected) * b_ei|g_ki``).
2. **integrate** one MCS with libRoadRunner (CVODE), as CC3D's free-floating SBML
   solver does.
3. **recruitment** per immune type (``update_populations``, ``use_ratio_flex``):
   the overcrowding queue loses ``Binomial(queue, 1-exp(-outflow))`` and is retried;
   each LOCAL cell is removed with probability ``1-exp(-local_ratio*outflow)``; a
   Poisson-tail count with rate ``local_ratio*inflow`` is requested. Placement is the
   mechanics backend's job (it reports failures back as ``spawn_failed``; failed
   cells join the queue, i.e. the nearby population, exactly like the source's
   ``try_add_immune_cells_by_type``).

At the first update the local immune populations are seeded (``init_fresh_immune_model``:
``floor(local_ratio * X0)`` cells, one more with probability equal to the remainder) and
the nearby surrogates are set to ``(1 - local_ratio) * X0``.

The model text comes from a registered generator (``model_ref``, e.g. ``price2015`` ->
:mod:`.ode_models.price2015`); inflow/outflow laws are blueprint expressions over the
ODE values (``ode[...]``) so the recruitment law is data, not code.

Outputs: ``ode_state`` (every model value: species, parameters, assignment rules),
``env`` (scalars other processes read: nearby immune counts, ``eta``, ``n_epithelial``),
``spawns`` ({cell type: count}) and ``removals`` ([cell ids]).
"""
from __future__ import annotations

import math

import numpy as np
from process_bigraph import Process

from .vexpr import VContext, compile_vexpr

_MODELS = {}


def _model_text(model_ref: str, num_epithelial: int, v_ini: float, s_to_mcs: float,
                cell_volume: float, reference: bool = False) -> str:
    if model_ref == "price2015":
        from .ode_models import price2015 as m
        fn = m.reference_model if reference else m.spatial_model
        return fn(num_epithelial, v_ini=v_ini, s_to_mcs=s_to_mcs, cell_volume=cell_volume)
    raise ValueError(f"unknown systemic ODE model_ref {model_ref!r}")


def load_roadrunner(model_text: str):
    """Antimony text -> a libRoadRunner instance (cached SBML per text)."""
    import roadrunner
    sbml = _MODELS.get(model_text)
    if sbml is None:
        import antimony
        antimony.clearPreviousLoads()
        if antimony.loadAntimonyString(model_text) < 0:
            raise ValueError("antimony load failed: " + antimony.getLastError())
        sbml = antimony.getSBMLString(antimony.getMainModuleName())
        _MODELS[model_text] = sbml
    return roadrunner.RoadRunner(sbml)


def rr_values(rr) -> dict:
    """Every model value by id: floating species, global parameters (incl. assignment
    rules such as ``Sigma1``/``R``/``D``) and boundary species."""
    m = rr.model
    out = {}
    for ids in (m.getFloatingSpeciesIds(), m.getBoundarySpeciesIds(), m.getGlobalParameterIds()):
        for k in ids:
            out[k] = float(rr[k])
    return out


def poisson_tail_count(rate: float, rng) -> int:
    """The source's ``inflow_by_type`` draw (sequential Poisson tail)."""
    if rate <= 0.0:
        return 0
    n = 0
    e = math.exp(-rate)
    s = 1.0
    while rng.random() < 1.0 - e * s:
        n += 1
        s += rate ** n / math.factorial(n)
    return n


def initial_ode_state(model_ref, num_epithelial, v_ini, s_to_mcs=60.0, cell_volume=25.0) -> dict:
    """The model's t=0 values (used to seed the shared ``ode_state`` store)."""
    rr = load_roadrunner(_model_text(model_ref, num_epithelial, v_ini, s_to_mcs, cell_volume))
    return rr_values(rr)


class HybridImmuneODEProcess(Process):
    """Config:

    model_ref, num_epithelial, v_ini, s_to_mcs, cell_volume, seed,
    count_vars {ODE var: count input}: default H/I/DH,
    field_vars {ODE var: field name}: default V->virus, F->ifn, C->chemokine, L->il10,
    resist: {types: [...], scalar: 'resist', b_ei: 'b_ei', g_ki: 'g_ki'},
    immune: {key: {var, cell_type, local_ratio, inflow, outflow, nearby, ratio_var}},
    seed_initial: bool (seed the initial local immune populations; default True).
    """

    config_schema = {
        "model_ref": {"_type": "string", "_default": "price2015"},
        "num_epithelial": {"_type": "integer", "_default": 1225},
        "v_ini": {"_type": "float", "_default": 0.0},
        "s_to_mcs": {"_type": "float", "_default": 60.0},
        "cell_volume": {"_type": "float", "_default": 25.0},
        "seed": {"_type": "integer", "_default": 0},
        "field_vars": {"_type": "map[string]", "_default": {
            "V": "virus", "F": "ifn", "C": "chemokine", "L": "il10"}},
        "resist": {"_type": "node", "_default": {
            "types": ["I"], "scalar": "resist", "b_ei": "b_ei", "g_ki": "g_ki"}},
        "immune": {"_type": "node", "_default": {}},
        "seed_initial": {"_type": "boolean", "_default": True},
    }

    def initialize(self, config):
        self._n = int(config["num_epithelial"])
        self._rr = load_roadrunner(_model_text(
            config["model_ref"], self._n, float(config["v_ini"]),
            float(config["s_to_mcs"]), float(config["cell_volume"])))
        self._t = 0.0
        self._rng = np.random.default_rng(int(config.get("seed", 0)))
        self._fields = dict(config.get("field_vars") or {})
        self._resist = dict(config.get("resist") or {})
        self._imm = {}
        for key, spec in (config.get("immune") or {}).items():
            self._imm[key] = {
                "var": spec["var"], "cell_type": spec["cell_type"],
                "ratio": float(spec.get("local_ratio", 1.0)),
                "inflow": compile_vexpr(spec["inflow"]),
                "outflow": compile_vexpr(spec["outflow"]),
                "nearby": spec.get("nearby", spec["var"] + "_nb"),
                "ratio_var": spec.get("ratio_var", spec["var"] + "_ratio"),
                "queue": 0,
            }
        self._seed_initial = bool(config.get("seed_initial", True))
        self._started = False

    def inputs(self):
        return {"H": "float", "I": "float", "DH": "float",
                "M": "float", "K": "float", "E": "float",
                "field_totals": "map[float]", "cell_table": "node", "cell_scalars": "node",
                "spawn_failed": "map[integer]"}

    def outputs(self):
        return {"ode_state": "overwrite[map[float]]", "env": "overwrite[map[float]]",
                "spawns": "overwrite[map[integer]]", "removals": "overwrite[list[string]]"}

    # -------------------------------------------------------------- helpers
    def _ctx(self, vals):
        return VContext(n=1, ode=vals)

    def _env(self):
        env = {"eta": self._n / 2.5e5, "n_epithelial": float(self._n), "t_mcs": self._t}
        for key, s in self._imm.items():
            env[f"{s['cell_type']}_nearby"] = float(self._rr[s["nearby"]]) + s["queue"]
            env[f"{s['var']}_nearby"] = env[f"{s['cell_type']}_nearby"]
        return env

    def _initial_seed(self):
        spawns = {}
        for key, s in self._imm.items():
            x0 = float(self._rr[s["var"]])
            local = s["ratio"] * x0
            n = int(math.floor(local)) if local > 1 else 0
            if self._rng.random() < local - n:
                n += 1
            spawns[s["cell_type"]] = spawns.get(s["cell_type"], 0) + n
            self._rr[s["ratio_var"]] = s["ratio"]
            self._rr[s["nearby"]] = (1.0 - s["ratio"]) * x0
        return spawns

    # -------------------------------------------------------------- update
    def update(self, inputs, interval=1):
        failed = inputs.get("spawn_failed") or {}
        for s in self._imm.values():
            s["queue"] += int(failed.get(s["cell_type"], 0))

        spawns: dict = {}
        removals: list = []
        if not self._started:
            self._started = True
            if self._seed_initial:
                spawns = self._initial_seed()

        rr = self._rr
        # 1. spatial -> ODE
        rr["H"] = float(inputs.get("H") or 0.0)
        rr["I"] = float(inputs.get("I") or 0.0)
        rr["DH"] = float(inputs.get("DH") or 0.0)
        for s in self._imm.values():
            local = float(inputs.get(s["var"]) or 0.0)
            rr[s["var"]] = local + float(rr[s["nearby"]]) + s["queue"]
        totals = inputs.get("field_totals") or {}
        for var, fname in self._fields.items():
            if fname in totals:
                rr[var] = float(totals[fname])
        tab = inputs.get("cell_table") or {}
        sc = (inputs.get("cell_scalars") or {}).get(self._resist.get("scalar", "resist"))
        resist_total = 0.0
        if sc is not None and tab.get("types") is not None:
            types = np.asarray(tab["types"], dtype=object)
            alive = np.asarray(tab.get("alive", np.ones(len(types), bool)), dtype=bool)
            sc = np.asarray(sc, dtype=float)
            m = min(sc.size, types.size)
            mask = np.isin(types[:m], list(self._resist.get("types", ["I"]))) & alive[:m]
            resist_total = float(sc[:m][mask].sum())
        rr["B_ei"] = resist_total * float(rr[self._resist.get("b_ei", "b_ei")])
        rr["G_ki"] = resist_total * float(rr[self._resist.get("g_ki", "g_ki")])

        # 2. integrate one MCS (or `interval` MCS)
        dt = float(interval)
        rr.oneStep(self._t, dt)
        self._t += dt
        vals = rr_values(rr)

        # 3. recruitment (update_populations)
        ids = list(tab["ids"] if tab.get("ids") is not None else [])
        types = np.asarray(tab["types"] if tab.get("types") is not None else [], dtype=object)
        alive = np.asarray(tab.get("alive", np.ones(len(ids), bool)), dtype=bool)
        for s in self._imm.values():
            ctx = self._ctx(vals)
            inflow = max(s["inflow"].scalar(ctx), 0.0)
            outflow = max(s["outflow"].scalar(ctx), 0.0)
            pr_rem = -math.expm1(-outflow)
            if s["queue"] > 0:
                s["queue"] -= int(self._rng.binomial(s["queue"], pr_rem))
            n_req = s["queue"]          # retried this step; failures come back next step
            s["queue"] = 0
            # local outflow: each live local cell of this type independently
            pr_out = -math.expm1(-s["ratio"] * outflow)
            if ids and pr_out > 0:
                idx = np.flatnonzero((types == s["cell_type"]) & alive)
                if idx.size:
                    gone = idx[self._rng.random(idx.size) < pr_out]
                    removals.extend(str(ids[i]) for i in gone)
            n_req += poisson_tail_count(s["ratio"] * inflow, self._rng)
            if n_req:
                spawns[s["cell_type"]] = spawns.get(s["cell_type"], 0) + n_req

        return {"ode_state": vals, "env": self._env(), "spawns": spawns, "removals": removals}


def run_reference_ode(*, num_epithelial: int, v0_ode: float = 0.0, frac_init_infected: float = 0.05,
                      days: float = 14.0, record_every_mcs: int = 60, model_ref: str = "price2015",
                      s_to_mcs: float = 60.0, cell_volume: float = 25.0,
                      variables=("H", "I", "V", "A", "P", "M", "K", "E", "C", "F", "L", "T", "D")) -> dict:
    """The source's ODE-only reference run (``SimDataSteppable``): the full 20-variable
    model at patch scale, ``V0 = v0 * num_epithelial`` with ``v0 = v0_ode/250000``; when
    ``v0_ode == 0``, ``I0 = int(num_epithelial * frac_init_infected)`` and ``H -= I0``.
    Returns ``{"t_days": [...], var: [...]}`` sampled every ``record_every_mcs`` MCS."""
    v_ini = (v0_ode / 2.5e5) * num_epithelial
    rr = load_roadrunner(_model_text(model_ref, num_epithelial, v_ini, s_to_mcs, cell_volume,
                                     reference=True))
    if v0_ode == 0:
        i0 = int(num_epithelial * frac_init_infected)
        rr["I"] = i0
        rr["H"] = float(rr["H"]) - i0
    n = int(round(days * 86400.0 / s_to_mcs))
    sel = ["time"] + [v for v in variables if v != "D"]
    res = rr.simulate(0, n, n // record_every_mcs + 1, sel)
    out = {"t_days": (res[:, 0] * s_to_mcs / 86400.0).tolist()}
    for i, v in enumerate(sel[1:], start=1):
        out[v] = res[:, i].tolist()
    if "D" in variables:
        out["D"] = (num_epithelial - res[:, sel.index("H")] - res[:, sel.index("I")]).tolist()
    return out
