"""Run driver for slab-engine blueprints: scenario overlays, recording, stopping.

``run_slab(blueprint, scenario=..., backend="cpm")`` compiles ONE blueprint (plus a
scenario overlay -- patch size, initial condition, seed; never biology) through the
single ``compile`` path, steps the composite one MCS at a time, records a time series
every ``record_every_mcs`` and spatial snapshots at requested days, and stops on the
blueprint's halt criteria (process-bigraph has no in-graph termination).

The recorded series are the paper's observables: epithelial counts from the tissue
(``H``, ``I``, ``D``), immune populations as the ODE sees them (local + nearby: ``M``,
``K``, ``E``) plus the local (spatially explicit) counts, field totals
(``V``, ``F``, ``C``, ``L`` = totalFieldIntegral/dim.z) and the global ODE compartments
(``A`` antibodies, ``P`` APCs, ``T``, ``X`` ...).
"""
from __future__ import annotations

import copy
import time
from pathlib import Path

import numpy as np

from .blueprint.model import Blueprint

MCS_PER_DAY = 1440

_TYPE_CODE = {"medium": 0, "H": 1, "I": 2, "D": 3, "M": 4, "NK": 5, "CD8": 6}

ODE_SERIES = ("M", "K", "E", "A", "P", "T", "X", "N", "B", "O", "W", "G",
              "Sigma1", "M_nb", "K_nb", "E_nb", "V", "F", "C", "L")


def _set(doc: dict, dotted: str, value) -> None:
    cur = doc
    parts = dotted.split(".")
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value


def scenario_overlay(*, patch_sites: int | None = None, v0_ode: float | None = None,
                     infected_fraction: float | None = None, seed: int | None = None,
                     tile: int = 5) -> dict:
    """The paper's scenario axes as a dotted-path overlay.

    ``patch_sites``: lattice side (175 -> the source's 1225-cell patch, eta 0.0049;
    500 -> the 1 mm patch, 10 000 cells, eta 0.04). ``v0_ode``: the source's initial
    viral load v0_ODE (the paper's 'initial viral load multiplier' m is v0_ODE = 50 m:
    m=1 -> 50 'non-lethal', m=10 -> 500 'lethal'); a non-zero load seeds no infected
    cells (``infected_fraction`` 0). ``seed``: replica seed (infection placement, rule
    draws, Metropolis, recruitment)."""
    ov: dict = {}
    if patch_sites is not None:
        n = int(patch_sites) // tile
        ov["domain.extent_um"] = [int(patch_sites), int(patch_sites), 2]
        ov["initial_state.block.shape"] = [n, n]
    if v0_ode is not None:
        ov["systemic_ode.coupling.v0_ode"] = float(v0_ode)
        if v0_ode > 0 and infected_fraction is None:
            infected_fraction = 0.0
    if infected_fraction is not None:
        ov["initial_state.infected_seed.fraction"] = float(infected_fraction)
    if seed is not None:
        ov["initial_state.infected_seed.seed"] = int(seed)
        ov["mechanics_mapping.rules_seed"] = int(seed)
        ov["mechanics_mapping.mechanics_seed"] = int(seed)
    return ov


def load_with_overlay(blueprint, overlay: dict | None = None) -> Blueprint:
    import yaml
    if isinstance(blueprint, Blueprint):
        doc = blueprint.to_dict()
    elif isinstance(blueprint, dict):
        doc = copy.deepcopy(blueprint)
    else:
        doc = yaml.safe_load(Path(blueprint).read_text(encoding="utf-8"))
    for k, v in (overlay or {}).items():
        _set(doc, k, v)
    return Blueprint.from_dict(doc)


def _type_grid(lab: np.ndarray, types) -> np.ndarray:
    code = np.array([_TYPE_CODE.get(str(t), 0) for t in types], dtype=np.uint8)
    return code[lab]


def run_slab(blueprint, *, scenario: dict | None = None, backend: str = "cpm",
             max_days: float = 14.0, record_every_mcs: int = 30,
             snapshot_days=(), snapshot_fields=True, snapshot_layers=(0,), snapshot_ids=False,
             progress_every_mcs: int = 0, progress=print, halt: bool = True,
             wall_limit_s: float | None = None) -> dict:
    from process_bigraph import Composite

    from .compile import compile as compile_blueprint
    from .core import build_core

    bp = load_with_overlay(blueprint, scenario)
    doc = compile_blueprint(bp, backend=backend)
    comp = Composite({"state": doc["state"]}, core=build_core())

    n_mcs = int(round(max_days * MCS_PER_DAY))
    snap_mcs = sorted({int(round(d * MCS_PER_DAY)) for d in snapshot_days})
    series: dict = {k: [] for k in ("t_days", "H", "I", "D", "M_local", "K_local", "E_local",
                                    *ODE_SERIES, "spawn_failed")}
    snaps: list = []
    t0 = time.perf_counter()

    def record(t):
        st = comp.state
        types = st.get("types") or {}
        counts = {k: 0 for k in ("H", "I", "D", "M", "NK", "CD8")}
        for v in types.values():
            if v in counts:
                counts[v] += 1
        ode = st.get("ode_state") or {}
        series["t_days"].append(t / MCS_PER_DAY)
        series["H"].append(counts["H"]); series["I"].append(counts["I"]); series["D"].append(counts["D"])
        series["M_local"].append(counts["M"]); series["K_local"].append(counts["NK"])
        series["E_local"].append(counts["CD8"])
        for k in ODE_SERIES:
            series[k].append(float(ode.get(k, np.nan)))
        series["spawn_failed"].append(int(sum((st.get("spawn_failed") or {}).values())))

    def snapshot(t):
        st = comp.state
        lg = st.get("label_grid") or {}
        lab = np.asarray(lg.get("labels")) if lg.get("labels") is not None else None
        rec = {"t_days": t / MCS_PER_DAY}
        if lab is not None:
            tg = _type_grid(lab, lg.get("types"))
            rec["epithelial"] = tg[:, :, 0].copy()
            rec["immune"] = tg[:, :, 1].copy() if tg.shape[2] > 1 else None
            if snapshot_ids and tg.shape[2] > 1:
                rec["immune_ids"] = lab[:, :, 1].astype(np.int32)       # cell identity (slots)
        if snapshot_fields:
            for name, g in (st.get("field_grid") or {}).items():
                g = np.asarray(g)
                for z in snapshot_layers:
                    rec[f"field_{name}_z{z}"] = g[:, :, z].astype(np.float32)
        snaps.append(rec)

    record(0)
    # The backend first emits its label grid during step 1, so a day-0 snapshot is
    # taken after that step (t = 1 MCS, recorded as such) -- the initial configuration.
    if 0 in snap_mcs:
        snap_mcs = sorted({1, *snap_mcs} - {0})
    stop_reason, t = None, 0
    for t in range(1, n_mcs + 1):
        comp.run(1.0)
        if t % record_every_mcs == 0:
            record(t)
        if t in snap_mcs:
            snapshot(t)
        if progress_every_mcs and t % progress_every_mcs == 0 and progress:
            el = time.perf_counter() - t0
            st = comp.state
            progress(f"  mcs {t} ({t / MCS_PER_DAY:.2f} d) H={st.get('ode_in_H')} I={st.get('ode_in_I')} "
                     f"V={float((st.get('field_totals') or {}).get('virus', 0)):.3g} "
                     f"{el / t * 1000:.0f} ms/mcs")
        h = comp.state.get("halt") or {}
        if halt and float(h.get("stop", 0)) > 0:
            stop_reason = int(h.get("reason", 0))
            break
        if wall_limit_s and time.perf_counter() - t0 > wall_limit_s:
            stop_reason = -1
            break
    if series["t_days"][-1] != t / MCS_PER_DAY:
        record(t)
    names = [c.get("name", "") for c in ((bp.mechanics_mapping or {}).get("halt") or [])]
    return {
        "series": series, "snapshots": snaps, "final_mcs": t,
        "stop": (names[stop_reason - 1] if stop_reason and stop_reason > 0 and stop_reason <= len(names)
                 else ("wall_limit" if stop_reason == -1 else None)),
        "wall_s": time.perf_counter() - t0, "scenario": dict(scenario or {}),
        "n_epithelial": int(comp.state.get("env", {}).get("n_epithelial", 0)),
    }
