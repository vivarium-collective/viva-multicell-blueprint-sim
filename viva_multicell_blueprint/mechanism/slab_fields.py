"""SlabFieldProcess: the slab engine's reaction-diffusion fields (backend-neutral).

The faithful counterpart of :class:`.fields.FieldProcess` for blueprints that run on a
layered slab domain (``mechanics_mapping.engine: slab``), e.g. the Sego et al. 2022
influenza model, whose CompuCell3D source uses a ``x * y * 2`` lattice -- epithelial
sheet in layer z=0, immune layer z=1 -- periodic in-plane and zero-flux out of plane.

Each MCS (``interval`` = 1), for every field, in the source's order:

1. **inside-cell uptake** then **inside-cell secretion** (CC3D ``uptakeInsideCell`` /
   ``secreteInsideCell``): a per-cell amount from an expression, spread uniformly over
   the cell's own voxels (``amount / volume`` per voxel). Uptake removes
   ``min(max, relative * c)`` per voxel.
2. **global secretion**: a per-site amount added to every lattice site (the source's
   ``<Secretion Type=...>`` entries set identically for all types, i.e. uniform).
3. **relative uptake by type** (``<Uptake Type=... RelativeUptakeRate=...>``).
4. **diffusion + decay (+ reaction)** over one MCS.

Diffusion integrator. For a field with no reaction term on a domain periodic in x/y,
the linear system ``dc/dt = D L c - q c`` (``L`` = the 7-point discrete Laplacian,
zero-flux in z) is integrated EXACTLY over the MCS in Fourier space -- the limit the
source's forward-Euler sub-stepping (``DiffusionSolverFE`` extra times per MCS)
converges to, at a fraction of the cost. Otherwise (a reaction term, or non-periodic
x/y) explicit forward Euler with ``dynamics.substeps`` is used, as in CC3D's
``ReactionDiffusionSolverFE``.

Expressions (:mod:`.vexpr`): per-cell amounts see ``field['f']`` (the cell's mean of
field ``f``), ``scalar['resist']``, ``size`` (cell volume), ``ode[...]``, ``env[...]``,
``const[...]``. Global terms / decay / initial values see the scalar tables only.
A reaction sees ``c`` (the local concentration).

Ports: ``label_grid`` (voxel owner ids for the field layers + id -> cell/type tables,
from the mechanics backend), ``cell_scalars`` (owner-id-indexed per-cell scalars from rules), ``ode_state``,
``env``. Outputs ``field_grid`` (3-D arrays), ``field_totals`` (sum / totals_divisor,
the source's ``totalFieldIntegral()/dim.z``) and ``cell_means`` ({field: array indexed
by voxel owner id}).
"""
from __future__ import annotations

import numpy as np
from process_bigraph import Process

from .vexpr import VContext, compile_vexpr


def _lap_eigs(n: int, periodic: bool) -> np.ndarray:
    """Eigenvalues of the 1-D 3-point discrete Laplacian (periodic -> Fourier modes)."""
    k = np.arange(n)
    if periodic:
        return 2.0 * np.cos(2.0 * np.pi * k / n) - 2.0
    return 2.0 * np.cos(np.pi * k / n) - 2.0     # Neumann (DCT-II) modes


def _laplacian(c: np.ndarray, periodic) -> np.ndarray:
    lap = np.zeros_like(c)
    for ax in range(c.ndim):
        if periodic[ax]:
            lap += np.roll(c, 1, axis=ax) + np.roll(c, -1, axis=ax) - 2.0 * c
        else:
            if c.shape[ax] == 1:
                continue
            lo = np.moveaxis(c, ax, 0)
            l = np.moveaxis(lap, ax, 0)
            l[1:] += lo[:-1] - lo[1:]
            l[:-1] += lo[1:] - lo[:-1]
    return lap


class _ExactDiffuser:
    """exp((D L - q) * t) for a grid periodic in x,y and zero-flux in z (nz small)."""

    def __init__(self, shape, d: float):
        nx, ny = shape[0], shape[1]
        nz = shape[2] if len(shape) > 2 else 1
        ex = _lap_eigs(nx, True)[:, None]
        ey = _lap_eigs(ny, True)[None, : ny // 2 + 1]
        self.nz = nz
        # z: Neumann modes via an orthonormal cosine basis (nz is 1 or 2 in practice).
        kz = np.arange(nz)
        self.z_eig = 2.0 * np.cos(np.pi * kz / nz) - 2.0 if nz > 1 else np.zeros(1)
        zz = np.arange(nz)
        basis = np.cos(np.pi * np.outer(kz, zz + 0.5) / nz)
        basis /= np.linalg.norm(basis, axis=1, keepdims=True)
        self.zb = basis                     # rows = modes, orthonormal
        self.xy_eig = ex + ey               # (nx, ny//2+1)
        self.d = d
        self._cache = {}

    def apply(self, c: np.ndarray, decay: float) -> np.ndarray:
        key = round(float(decay), 15)
        fac = self._cache.get(key)
        if fac is None:
            fac = [np.exp(self.d * (self.xy_eig + zi) - decay) for zi in self.z_eig]
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[key] = fac
        c3 = c if c.ndim == 3 else c[..., None]
        modes = np.tensordot(c3, self.zb.T, axes=([2], [0]))       # (nx, ny, nz) z-modes
        out_modes = np.empty_like(modes)
        for m in range(self.nz):
            fm = np.fft.rfft2(modes[..., m])
            out_modes[..., m] = np.fft.irfft2(fm * fac[m], s=modes.shape[:2])
        out = np.tensordot(out_modes, self.zb, axes=([2], [0]))
        np.maximum(out, 0.0, out=out)
        return out if c.ndim == 3 else out[..., 0]


class SlabFieldProcess(Process):
    """See module docstring. Config:

    grid_shape [nx, ny, nz]; boundary [bx, by, bz] each 'periodic'|'noflux';
    totals_divisor (default nz); fields: [{name, d, decay | decay_expr,
    dynamics:{substeps}, initial (expr), reaction (expr in c),
    secrete_inside:[{type, amount}], uptake_inside:[{type, relative, max}],
    global_secretion (expr), uptake_by_type:[{type, relative, max}]}];
    const {name: float}.
    """

    config_schema = {
        "grid_shape": {"_type": "list[integer]", "_default": [50, 50, 2]},
        "boundary": {"_type": "list[string]", "_default": ["periodic", "periodic", "noflux"]},
        "totals_divisor": {"_type": "float", "_default": 0.0},
        "fields": {"_type": "list[node]", "_default": []},
        "const": {"_type": "map[float]", "_default": {}},
        "integrator": {"_type": "string", "_default": "auto"},
    }

    def initialize(self, config):
        self._shape = tuple(int(n) for n in config["grid_shape"])
        bnd = list(config.get("boundary") or [])
        bnd += ["noflux"] * (len(self._shape) - len(bnd))
        self._periodic = [b == "periodic" for b in bnd[: len(self._shape)]]
        div = float(config.get("totals_divisor") or 0.0)
        self._div = div if div > 0 else float(self._shape[2] if len(self._shape) > 2 else 1)
        self._const = {k: float(v) for k, v in (config.get("const") or {}).items()}
        mode = config.get("integrator", "auto")
        xy_periodic = len(self._shape) >= 2 and self._periodic[0] and self._periodic[1]
        self._fields = []
        for f in config.get("fields") or []:
            dyn = f.get("dynamics") or {}
            spec = {
                "name": f["name"],
                "d": float(f.get("d", f.get("D", 0.0))),
                "decay": float(f.get("decay", 0.0)),
                "decay_expr": compile_vexpr(f["decay_expr"]) if f.get("decay_expr") else None,
                "decay_cap": float(f.get("decay_cap", np.inf)),
                "substeps": max(1, int(dyn.get("substeps", 1))),
                "initial": compile_vexpr(f["initial"]) if f.get("initial") not in (None, "", 0) else None,
                "reaction": compile_vexpr(f["reaction"]) if f.get("reaction") else None,
                "secrete": [(s["type"], compile_vexpr(s["amount"])) for s in f.get("secrete_inside") or []],
                "uptake": [(u["type"], compile_vexpr(u["relative"]), float(u.get("max", 1e12)))
                           for u in f.get("uptake_inside") or []],
                "global": compile_vexpr(f["global_secretion"]) if f.get("global_secretion") else None,
                "uptake_type": [(u["type"], compile_vexpr(u["relative"]), float(u.get("max", 1e12)))
                                for u in f.get("uptake_by_type") or []],
            }
            use_exact = (mode in ("auto", "exact") and spec["reaction"] is None and xy_periodic
                         and len(self._shape) == 3)
            spec["exact"] = _ExactDiffuser(self._shape, spec["d"]) if use_exact else None
            if spec["exact"] is None:
                dt = 1.0 / spec["substeps"]
                if not dt * spec["d"] * 2 * len(self._shape) < 1.0:
                    raise ValueError(f"field {spec['name']}: forward-Euler substeps too few for D")
            self._fields.append(spec)
        self._grids = {f["name"]: np.zeros(self._shape, dtype=np.float64) for f in self._fields}
        self._initialized = False

    def inputs(self):
        return {"label_grid": "node", "cell_scalars": "node",
                "ode_state": "map[float]", "env": "map[float]"}

    def outputs(self):
        return {"field_grid": "overwrite[map[node]]", "field_totals": "overwrite[map[float]]",
                "cell_means": "overwrite[node]"}

    # ------------------------------------------------------------------ helpers
    def _scalar_ctx(self, ode, env):
        return VContext(n=1, ode=ode, env=env, const=self._const)

    def _cell_tables(self, lg):
        labels = lg.get("labels") if isinstance(lg, dict) else None
        if labels is None:
            return None
        labels = np.asarray(labels)
        if labels.shape != self._shape:
            raise ValueError(f"label_grid shape {labels.shape} != field grid {self._shape}")
        ids = list(lg["ids"] if lg.get("ids") is not None else [])
        types = np.asarray(lg["types"] if lg.get("types") is not None else [], dtype=object)
        n = len(ids)
        flat = labels.ravel()
        vol = np.bincount(flat, minlength=n).astype(float)[:n]
        return {"labels": labels, "flat": flat, "ids": ids, "types": types, "n": n, "vol": vol}

    def _means(self, tab):
        n, flat, vol = tab["n"], tab["flat"], tab["vol"]
        out = {}
        with np.errstate(divide="ignore", invalid="ignore"):
            for name, g in self._grids.items():
                s = np.bincount(flat, weights=g.ravel(), minlength=n)[:n]
                out[name] = np.where(vol > 0, s / np.where(vol > 0, vol, 1.0), 0.0)
        return out

    def _per_cell_ctx(self, tab, idx, means, scalars, ode, env):
        sc = {}
        for key, per_id in scalars.items():
            sc[key] = per_id[idx]
        return VContext(n=len(idx), size=tab["vol"][idx],
                        field={k: v[idx] for k, v in means.items()},
                        scalar=sc, ode=ode, env=env, const=self._const)

    # ------------------------------------------------------------------ update
    def update(self, inputs, interval=1):
        ode = {k: float(v) for k, v in (inputs.get("ode_state") or {}).items()}
        env = {k: float(v) for k, v in (inputs.get("env") or {}).items()}
        sctx = self._scalar_ctx(ode, env)
        if not self._initialized:
            for f in self._fields:
                if f["initial"] is not None:
                    self._grids[f["name"]][...] = f["initial"].scalar(sctx)
            self._initialized = True

        tab = self._cell_tables(inputs.get("label_grid") or {})
        scalars = {}
        if tab is not None:
            # per-cell scalars (e.g. resistance) arrive owner-id-indexed from the rules;
            # ids minted since (new immune cells) default to 0.
            for key, arr in (inputs.get("cell_scalars") or {}).items():
                a = np.zeros(tab["n"])
                arr = np.asarray(arr, dtype=float)
                m = min(a.size, arr.size)
                a[:m] = arr[:m]
                scalars[key] = a
            means = self._means(tab)

        n_mcs = max(int(round(float(interval))), 1)
        for _ in range(n_mcs):
            for f in self._fields:
                g = self._grids[f["name"]]
                if tab is not None:
                    self._inside_cell(f, g, tab, means, scalars, ode, env)
                if f["global"] is not None:
                    g += f["global"].scalar(sctx)
                if tab is not None:
                    for typ, rel, mx in f["uptake_type"]:
                        r = rel.scalar(sctx)
                        mask = tab["types"][tab["flat"]] == typ if tab["n"] else None
                        if mask is not None and mask.any():
                            gv = g.reshape(-1)
                            gv[mask] -= np.minimum(mx, r * gv[mask])
                decay = f["decay"]
                if f["decay_expr"] is not None:
                    decay = min(f["decay_cap"], f["decay_expr"].scalar(sctx))
                self._grids[f["name"]] = self._diffuse(f, g, decay, sctx)
            if tab is not None and n_mcs > 1:
                means = self._means(tab)

        totals = {name: float(g.sum() / self._div) for name, g in self._grids.items()}
        cell_means = self._means(tab) if tab is not None else {}
        return {"field_grid": {k: v.copy() for k, v in self._grids.items()},
                "field_totals": totals, "cell_means": cell_means}

    def _inside_cell(self, f, g, tab, means, scalars, ode, env):
        n = tab["n"]
        if not n or not (f["secrete"] or f["uptake"]):
            return
        types = tab["types"]
        flat_g = g.reshape(-1)
        flat_l = tab["flat"]
        for typ, rel, mx in f["uptake"]:
            idx = np.flatnonzero(types == typ)
            if idx.size == 0:
                continue
            per_cell = rel(self._per_cell_ctx(tab, idx, means, scalars, ode, env))
            per_id = np.zeros(n)
            per_id[idx] = per_cell
            r = per_id[flat_l]
            hit = r > 0
            flat_g[hit] -= np.minimum(mx, r[hit] * flat_g[hit])
        for typ, amt in f["secrete"]:
            idx = np.flatnonzero(types == typ)
            if idx.size == 0:
                continue
            per_cell = amt(self._per_cell_ctx(tab, idx, means, scalars, ode, env))
            per_pix = np.zeros(n)
            with np.errstate(divide="ignore", invalid="ignore"):
                per_pix[idx] = np.where(tab["vol"][idx] > 0, per_cell / tab["vol"][idx], 0.0)
            add = per_pix[flat_l]
            flat_g += add
        np.maximum(g, 0.0, out=g)

    def _diffuse(self, f, g, decay, sctx):
        if f["exact"] is not None:
            return f["exact"].apply(g, decay)
        dt = 1.0 / f["substeps"]
        d = f["d"]
        for _ in range(f["substeps"]):
            rate = d * _laplacian(g, self._periodic) - decay * g
            if f["reaction"] is not None:
                ctx = VContext(n=g.size, c=g.reshape(-1), ode=sctx.ode, env=sctx.env, const=self._const)
                rate += f["reaction"](ctx).reshape(g.shape)
            g = np.maximum(g + dt * rate, 0.0)
        return g
