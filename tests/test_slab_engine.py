"""Slab engine (compile/slab.py): the faithful layered-slab mechanism used by the Sego
2022 influenza baseline. Unit checks of each piece + a small end-to-end run."""
from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pytest

from viva_multicell_blueprint.mechanism.slab_fields import _ExactDiffuser, _laplacian
from viva_multicell_blueprint.mechanism.vexpr import VContext, VExprError, compile_vexpr

ROOT = Path(__file__).resolve().parents[1]
BP = ROOT / "tests" / "data" / "influenza_sego2022_faithful.yaml"


def _bp_path():
    if BP.exists():
        return BP
    ws = Path.home() / "PycharmProjects/viva-multicell-blueprint/workspace/blueprints/influenza_sego2022_faithful.yaml"
    if ws.exists():
        return ws
    pytest.skip("faithful Sego blueprint not available")


# --------------------------------------------------------------------- vexpr
def test_vexpr_vectorized_tables_and_functions():
    e = compile_vexpr("ode['g'] * field['v'] + hilln(env['X'], 2.0, 2) * (1 - scalar['r'])")
    ctx = VContext(n=3, field={"v": np.array([0., 1., 2.])}, scalar={"r": np.array([0., .5, 1.])},
                   ode={"g": 2.0}, env={"X": 2.0})
    assert np.allclose(e(ctx), [0.5, 2.25, 4.0])
    assert compile_vexpr("hilln(0, 1, 2)").scalar(VContext()) == 0.0
    assert compile_vexpr("max(neighbors.shared_surface['H'] - 2, 0)")(
        VContext(n=2, shared_surface={"H": np.array([3., 1.])})).tolist() == [1.0, 0.0]


def test_vexpr_rejects_outside_grammar():
    for bad in ("__import__('os')", "a.b", "f(1)", "x[0]", "lambda: 1", "'s'"):
        with pytest.raises(VExprError):
            compile_vexpr(bad)


def test_vexpr_collapses_yaml_newlines():
    assert compile_vexpr("1 +\n  2\n/ 2").scalar(VContext()) == 2.0


# --------------------------------------------------------------------- fields
@pytest.mark.parametrize("d,q", [(7.79, 0.0779), (0.18, 3e-4)])
def test_exact_diffuser_matches_fine_forward_euler(d, q):
    rng = np.random.default_rng(0)
    c = rng.random((24, 18, 2)); c[5, 5, 0] = 30.0
    ex = _ExactDiffuser(c.shape, d).apply(c, q)
    g = c.copy(); n = 3000
    for _ in range(n):
        g = g + (1 / n) * (d * _laplacian(g, [True, True, False]) - q * g)
    assert np.abs(ex - g).max() / np.abs(g).max() < 2e-3
    assert ex.sum() == pytest.approx(c.sum() * np.exp(-q), rel=1e-9)


# --------------------------------------------------------------------- backend
def _backend(side=20):
    from process_bigraph import allocate_core

    from viva_multicell_blueprint.backends.cpm_slab_backend import CPMSlabBackend
    from viva_multicell_blueprint.compile import compile as C
    from viva_multicell_blueprint.slab_run import load_with_overlay, scenario_overlay
    bp = load_with_overlay(_bp_path(), scenario_overlay(patch_sites=side, seed=3))
    node = C(bp, "cpm")["state"]["mechanics"]
    return CPMSlabBackend(node["config"], core=allocate_core())


def _brute_surface(lab, types, periodic=True):
    """CC3D NeighborTracker: count first-order face neighbours, medium excluded."""
    nx, ny, nz = lab.shape
    out = {}
    for x in range(nx):
        for y in range(ny):
            for z in range(nz):
                a = lab[x, y, z]
                if a == 0:
                    continue
                for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                    X, Y, Z = x + dx, y + dy, z + dz
                    if periodic:
                        X %= nx; Y %= ny
                    if not (0 <= X < nx and 0 <= Y < ny and 0 <= Z < nz):
                        continue
                    b = lab[X, Y, Z]
                    if b == 0 or b == a:
                        continue
                    out[(a, types[b])] = out.get((a, types[b]), 0) + 1
    return out


def test_face_surfaces_match_cc3d_definition():
    be = _backend(20)
    be._do_spawns({"M": 3, "CD8": 2})
    be._world.step(5)
    be._refresh_labels()
    out = be._emit({})
    tab = out["cell_table"]
    lab = be._slot_labels_full
    brute = _brute_surface(lab, be._slot_type)
    for (slot, t), cnt in brute.items():
        assert tab["surface"][t][slot] == cnt
    total = sum(v.sum() for v in tab["surface"].values())
    assert total == sum(brute.values())


def test_frozen_epithelium_never_moves_and_immune_layer_only():
    be = _backend(20)
    lab0 = be._slot_labels_full[:, :, 0].copy()
    be._do_spawns({"M": 4})
    for _ in range(10):
        be._world.step(2)
    be._refresh_labels()
    assert np.array_equal(be._slot_labels_full[:, :, 0], lab0)       # sheet static
    imm = be._slot_labels_full[:, :, 1]
    imm_types = {be._slot_type[s] for s in np.unique(imm) if s}
    assert imm_types <= {"M", "NK", "CD8"}
    vols = np.bincount(be._slot_labels_full.ravel())
    for s, t in enumerate(be._slot_type):
        if t == "M" and be._slot_alive[s]:
            assert 4 <= vols[s] <= 40                                 # a 2x2 seed grows toward 25


def test_placement_picks_field_maximum_among_samples():
    be = _backend(30)
    g = np.zeros((30, 30, 2)); g[10, 12, 1] = 5.0
    be._spawn_frac = 1.0                                             # sample every open site
    be._field_grid = {"virus": g}
    pos = be._place("M", be._open_mask(), g[:, :, 1])
    assert pos == (10, 12)


# --------------------------------------------------------------------- end to end
def test_small_patch_runs_and_conserves_epithelium():
    from viva_multicell_blueprint.slab_run import run_slab, scenario_overlay
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r = run_slab(_bp_path(), scenario=scenario_overlay(patch_sites=40, seed=2),
                     max_days=60 / 1440, record_every_mcs=20, snapshot_days=(0, 30 / 1440))
    s = r["series"]
    n = r["n_epithelial"]
    assert n == 64
    assert all(h + i + d == n for h, i, d in zip(s["H"], s["I"], s["D"]))
    assert s["I"][0] == int(0.05 * 64)
    assert s["M_local"][-1] >= 1                     # macrophages seeded at the homeostatic level
    assert s["V"][-1] > 0                            # infected cells release virus
    # a day-0 snapshot holds the initial configuration (taken after the first step)
    snap0 = r["snapshots"][0]
    assert snap0["t_days"] == 1 / 1440 and "epithelial" in snap0
    assert int((snap0["epithelial"] > 0).sum()) > 0
    assert len(r["snapshots"]) == 2


def test_reference_ode_fig3_dead_cells():
    """The source's ODE-only reference at the Fig 3 patch: near-total epithelial death by
    day 2 (paper Fig 3B black line)."""
    from viva_multicell_blueprint.mechanism.hybrid_immune import run_reference_ode
    ref = run_reference_ode(num_epithelial=1225, frac_init_infected=0.05, days=2.0, record_every_mcs=1440)
    assert ref["D"][-1] == pytest.approx(1217, abs=5)
    assert ref["M"][0] == pytest.approx(104.6, abs=0.1)


# --------------------------------------------------------------------- z boundary
def _contact_energy(lab, cell_type, J, periodic_axes):
    """Brute-force total contact energy over 26-neighbour unordered voxel pairs with
    different owners (medium = owner 0 participates; medium-medium contributes 0)."""
    nx, ny, nz = lab.shape
    E = 0.0
    offs = [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
            if (dx, dy, dz) > (0, 0, 0)]
    for dx, dy, dz in offs:
        for x in range(nx):
            for y in range(ny):
                for z in range(nz):
                    X, Y, Z = x + dx, y + dy, z + dz
                    ok = True
                    for ax, (v, n) in enumerate(((X, nx), (Y, ny), (Z, nz))):
                        if not 0 <= v < n:
                            if periodic_axes[ax]:
                                continue
                            ok = False
                    if not ok:
                        continue
                    a, b = lab[x, y, z], lab[X % nx, Y % ny, Z % nz]
                    if a != b:
                        E += J(cell_type[a], cell_type[b])
    return E


def test_wrap_halved_and_ceiling_equal_true_noflux_energy():
    rng = np.random.default_rng(5)
    nx = ny = 10
    tiles = (nx // 5) * (ny // 5)
    epi = ["H", "I", "D"]
    imm = ["M", "NK", "CD8"]
    raw = {("H", "M"): 20, ("I", "M"): 10, ("D", "NK"): 20, ("H", "medium"): 25, ("I", "NK"): 10,
           ("M", "NK"): 10, ("M", "medium"): 10, ("NK", "medium"): 10, ("H", "H"): 5, ("H", "I"): 5,
           ("I", "D"): 5, ("M", "M"): 25, ("D", "medium"): 25, ("H", "NK"): 20, ("D", "M"): 20,
           ("I", "CD8"): 10, ("H", "CD8"): 20, ("D", "CD8"): 20, ("CD8", "medium"): 10, ("M", "CD8"): 10,
           ("NK", "CD8"): 25, ("CD8", "CD8"): 25, ("NK", "NK"): 25, ("D", "D"): 5, ("I", "I"): 5, ("H", "D"): 5}
    def J(a, b):
        if a == "medium" and b == "medium":
            return 0.0
        return float(raw.get((a, b), raw.get((b, a), 0.0)))
    frozen = set(epi)
    for trial in range(3):
        types = ["medium"]
        lab = np.zeros((nx, ny, 2), dtype=int)
        for t in range(tiles):                                   # 5x5 frozen tiles in z0
            i, j = divmod(t, ny // 5)
            types.append(epi[rng.integers(3)])
            lab[5 * i:5 * i + 5, 5 * j:5 * j + 5, 0] = len(types) - 1
        for _ in range(6):                                       # random immune blobs in z1
            types.append(imm[rng.integers(3)])
            x, y = rng.integers(0, nx), rng.integers(0, ny)
            for _ in range(8):
                lab[x % nx, y % ny, 1] = len(types) - 1
                x += rng.integers(-1, 2); y += rng.integers(-1, 2)
        e_true = _contact_energy(lab, types, J, (True, True, False))
        # ceiling: an inert extra layer, periodic everywhere
        ceil = np.concatenate([lab, np.full((nx, ny, 1), len(types))], axis=2)
        types_c = types + ["__ceiling__"]
        e_ceil = _contact_energy(ceil, types_c, lambda a, b: 0.0 if "__ceiling__" in (a, b) else J(a, b),
                                 (True, True, True))
        # wrap_halved: 2 layers periodic everywhere, frozen x non-frozen contacts halved
        e_wrap = _contact_energy(lab, types, lambda a, b: J(a, b) * (0.5 if (a in frozen) != (b in frozen) else 1.0),
                                 (True, True, True))
        assert e_ceil == pytest.approx(e_true)
        assert e_wrap == pytest.approx(e_true)
