"""CPMSlabBackend: viva-cpm on a layered slab (the slab engine's CPM mechanics node).

Reproduces the CompuCell3D lattice of Sego et al. 2022 (``ViralInfectionVTM.xml``) on
the unmodified viva-cpm 0.1.x engine:

* **Layered slab** ``nx * ny * nz`` (the source uses nz = 2: epithelial sheet in z=0,
  immune layer in z=1), Potts neighbour order 3 (26-neighbourhood), temperature 10.
* **Periodic in x/y, zero-flux in z.** viva-cpm takes one boundary for all axes, so a
  frozen, energetically inert "ceiling" layer is added at z = nz (J = 0 with every
  type) and the whole lattice is made periodic: wrapping in z then meets only the
  inert ceiling, which is equivalent to no neighbour (zero-flux) for the Hamiltonian.
* **Frozen types** (the source's ``Freeze=""`` epithelial types): cells of these types
  get a prohibitive volume stiffness, so any copy that changes their volume -- i.e.
  every copy into or out of them -- is rejected; their footprint never changes.
* **Saturating chemotaxis** (the source sets each immune cell's lambda every MCS to
  ``lambda / (1 + c(COM))``): viva-cpm's chemotaxis lambda is per type, so each
  chemotaxing type is split into ``chemotaxis_buckets`` hidden sub-types with lambda
  ``lambda * f_k`` (``f = 1/(1+c)`` quantized; error <= 1/(2*buckets) of lambda); every
  cell is re-bucketed each MCS. Sub-types share the base type's contact energies and
  are reported under the base type name.
* **Immune recruitment / removal** (``spawns`` / ``removals`` inputs): placement is the
  source's ``new_immune_cell_by_type`` -- sample medium sites of the immune layer,
  keep those with an open ``seed_side x seed_side`` patch (not crossing the domain
  edge), stop after ``sample_frac * nx * ny`` open sites, place a seed block at the
  sampled site with the highest target-field value. viva-cpm cannot add cells after
  ``finalize``, so a step with placements REBUILDS the World from the current lattice
  (every cell re-painted voxel-for-voxel, fields and chemotaxis restored). Failed
  placements (no open site) are reported in ``spawn_failed``.

Outputs, besides the contract maps (``types``/``alive``/``positions``/``sizes``):
``label_grid`` (voxel owner SLOT per physical field voxel + slot -> id/type tables, for
the field engine) and ``cell_table`` (slot-indexed arrays: ids, types, alive, volume,
face-contact surface by type -- the CC3D NeighborTracker common surface area, first-
order neighbours, medium excluded). Slots are append-only, so arrays published on
earlier steps stay aligned.
"""
from __future__ import annotations

import math

import numpy as np

from viva_cpm import cpm_core

from viva_multicell_blueprint.compile.base import MechanicsBackend

MEDIUM = "medium"
FREEZE_LAMBDA = 1.0e8
_CEIL = "__ceiling__"


class CPMSlabBackend(MechanicsBackend):

    # ------------------------------------------------------------------ init
    def initialize(self, config):
        bp = config.get("backend_params") or {}
        self._dims = tuple(int(v) for v in bp["dims"])                 # physical nx, ny, nz
        bnd = list(bp.get("boundary") or ["periodic", "periodic", "noflux"])
        self._xy_periodic = bnd[0] == "periodic" and bnd[1] == "periodic"
        if not self._xy_periodic and any(b == "periodic" for b in bnd):
            raise NotImplementedError("CPMSlabBackend: only periodic-x/y or all-noflux")
        nx, ny, nz = self._dims
        # zero-flux z on a lattice that is periodic in x/y (viva-cpm has one boundary
        # for all axes). "wrap_halved" (default for a 2-layer slab): keep nz = 2 and
        # wrap z too, so each cross-layer neighbour pair is seen twice -- exact once
        # every cross-layer contact energy is halved (valid because the frozen layer is
        # fully tiled, so frozen types meet non-frozen ones ONLY across layers).
        # "ceiling": add an inert frozen layer (J = 0) above instead.
        zmode = bp.get("z_boundary_mode") or ("wrap_halved" if nz == 2 else "ceiling")
        noflux_z = self._xy_periodic and bnd[2] == "noflux"
        self._wrap_halved = noflux_z and zmode == "wrap_halved"
        self._ceiling = noflux_z and not self._wrap_halved
        self._lat_dims = (nx, ny, nz + 1 if self._ceiling else nz)
        self._boundary = "periodic" if self._xy_periodic else "noflux"
        self._order = int(bp.get("neighbor_order", 3))
        self._temp = float(bp.get("temperature", 10.0))
        self._seed = int(bp.get("seed", 0))
        self._mcs = int(bp.get("mcs_per_update", 1))
        self._rng = np.random.default_rng(self._seed + 7919)
        self._n_rebuilds = 0

        # ---- types: blueprint names -> base tags (medium 0), + hidden sub-types
        names = [MEDIUM] + [ct["name"] if isinstance(ct, dict) else str(ct)
                            for ct in (config.get("cell_types") or [])]
        self._base_tag = {n: i for i, n in enumerate(dict.fromkeys(names))}
        self._frozen = set(bp.get("frozen_types") or [])
        self._volume = {}
        self._lambda = {}
        for ct in config.get("cell_types") or []:
            if isinstance(ct, dict):
                self._volume[ct["name"]] = float(ct.get("target_size", 25.0))
                mech = ct.get("mechanics") or {}
                self._lambda[ct["name"]] = float(mech.get("lambda_volume", bp.get("lambda_volume", 9.0)))

        # chemotaxis: [{field, type, lambda, saturating}]
        self._chemo = list(bp.get("chemotaxis") or [])
        self._K = int(bp.get("chemotaxis_buckets", 100))
        self._chemo_types = {}
        for c in self._chemo:
            self._chemo_types.setdefault(c["type"], []).append(c)
        tag = len(self._base_tag)
        self._tag_name = {v: k for k, v in self._base_tag.items()}
        self._bucket_tag = {}                           # (type, k) -> tag
        for t in self._chemo_types:
            for k in range(self._K):
                self._bucket_tag[(t, k)] = tag
                self._tag_name[tag] = t
                tag += 1
        self._ceil_tag = tag
        self._tag_name[tag] = _CEIL
        self._n_tags = tag + 1

        # contact (J) between blueprint type names; sub-types inherit the base rows
        self._J = {}
        for a in config.get("adhesion") or []:
            self._J[(a["a"], a["b"])] = float(a["strength"])
            self._J[(a["b"], a["a"])] = float(a["strength"])

        # chemotaxis fields actually needed by the engine (in a fixed order)
        self._chemo_fields = list(dict.fromkeys(c["field"] for c in self._chemo))

        sp = dict(bp.get("spawn") or {})
        self._spawn_layer = int(sp.get("layer", 1))
        self._spawn_frac = float(sp.get("sample_frac", 0.01))
        self._seed_side = int(sp.get("seed_side", 2))
        self._spawn_field = dict(sp.get("target_field") or {})
        self._emit_maps = bool(bp.get("emit_maps", True))

        # ---- cells -> slots
        self._slot_ids = [None]          # slot 0 = medium
        self._slot_type = [MEDIUM]
        self._slot_alive = [False]
        self._slot_bucket = [None]
        self._id_slot = {}
        self._next_spawn = {}
        cells = config.get("initial_state") or []
        for c in cells:
            self._new_slot(str(c["id"]), str(c["type"]))
        self._field_grid = {}
        self._build_world(initial_cells=cells)
        if self._wrap_halved:
            st = self._static_layers(self._slot_labels_full)
            if len(st) != 1:
                raise ValueError("z_boundary_mode wrap_halved needs exactly one layer fully "
                                 "tiled by frozen cells (the epithelial sheet); use 'ceiling'")
        self._lineage = {}

    def _new_slot(self, bid, typ):
        s = len(self._slot_ids)
        self._slot_ids.append(bid)
        self._slot_type.append(typ)
        self._slot_alive.append(True)
        self._slot_bucket.append(self._K - 1 if typ in self._chemo_types else None)
        self._id_slot[bid] = s
        return s

    def _tag_of_slot(self, s):
        t = self._slot_type[s]
        b = self._slot_bucket[s]
        if b is not None and t in self._chemo_types:
            return self._bucket_tag[(t, b)]
        return self._base_tag[t]

    # ------------------------------------------------------------------ world
    def _new_world(self):
        return cpm_core.World(self._lat_dims, self._boundary, self._order, self._temp)

    def _apply_contacts(self, w):
        name = self._tag_name
        tags = range(self._n_tags)
        for a in tags:
            na = name[a]
            for b in range(a, self._n_tags):
                nb = name[b]
                if na == _CEIL or nb == _CEIL:
                    j = 0.0
                elif na == MEDIUM and nb == MEDIUM:
                    continue
                else:
                    j = self._J.get((na, nb))
                    if j is None:
                        continue
                    if self._wrap_halved and ((na in self._frozen) != (nb in self._frozen)):
                        j = 0.5 * j
                w.set_contact(a, b, j)

    def _add_cell(self, w, typ, tag):
        if typ in self._frozen:
            lam = FREEZE_LAMBDA
        else:
            lam = self._lambda.get(typ, 9.0)
        return w.add_cell(int(tag), float(self._volume.get(typ, 25.0)), float(lam), 0.0, 0.0)

    def _build_world(self, initial_cells=None, extra=None):
        """(Re)build the engine World. ``initial_cells``: blueprint cells with ``block``
        [x0,y0,z0,x1,y1,z1]; otherwise the current lattice (slot labels) is re-painted,
        plus ``extra``: [(slot, [x0,y0,z0,x1,y1,z1])] new seed blocks."""
        w = self._new_world()
        cpm_of_slot = {}
        if initial_cells is not None:
            for c in initial_cells:
                s = self._id_slot[str(c["id"])]
                cid = self._add_cell(w, self._slot_type[s], self._tag_of_slot(s))
                cpm_of_slot[s] = cid
            for c in initial_cells:
                x0, y0, z0, x1, y1, z1 = (int(v) for v in c["block"])
                w.seed_block(cpm_of_slot[self._id_slot[str(c["id"])]], x0, y0, z0, x1, y1, z1)
        else:
            lab = self._slot_labels_full
            live = [s for s in range(1, len(self._slot_ids)) if self._slot_alive[s]]
            for s in live:
                cpm_of_slot[s] = self._add_cell(w, self._slot_type[s], self._tag_of_slot(s))
            # re-paint: contiguous x-runs per (y, z) row, per owner
            nx = lab.shape[0]
            for z in range(lab.shape[2]):
                plane = lab[:, :, z]
                for y in np.flatnonzero((plane > 0).any(axis=0)):
                    row = plane[:, y]
                    xs = np.flatnonzero(row)
                    if xs.size == 0:
                        continue
                    owners = row[xs]
                    brk = np.flatnonzero((np.diff(xs) != 1) | (np.diff(owners) != 0)) + 1
                    starts = np.r_[0, brk]
                    ends = np.r_[brk, xs.size]
                    for a, b in zip(starts, ends):
                        s = int(owners[a])
                        cid = cpm_of_slot.get(s)
                        if cid is not None:
                            w.seed_block(cid, int(xs[a]), int(y), z, int(xs[b - 1]) + 1, int(y) + 1, z + 1)
            for s, blk in extra or []:
                cpm_of_slot[s] = self._add_cell(w, self._slot_type[s], self._tag_of_slot(s))
                x0, y0, z0, x1, y1, z1 = blk
                w.seed_block(cpm_of_slot[s], x0, y0, z0, x1, y1, z1)
        if self._ceiling:
            nx, ny, nzl = self._lat_dims
            ceil = w.add_cell(int(self._ceil_tag), float(nx * ny), FREEZE_LAMBDA, 0.0, 0.0)
            w.seed_block(ceil, 0, 0, nzl - 1, nx, ny, nzl)
            self._ceil_cpm = ceil
        self._apply_contacts(w)
        for fname in self._chemo_fields:
            idx = w.add_field(fname, 0.0, 0.0)
            for t, specs in self._chemo_types.items():
                for c in specs:
                    if c["field"] != fname:
                        continue
                    for k in range(self._K):
                        f = (k + 0.5) / self._K if c.get("saturating", True) else 1.0
                        w.set_chemotaxis(idx, int(self._bucket_tag[(t, k)]), float(c["lambda"]) * f)
        seed = (self._seed * 1000003 + self._n_rebuilds) % (2 ** 63)
        w.finalize(int(seed))
        self._n_rebuilds += 1
        self._world = w
        n = w.n_cells() + 1
        self._cpm_to_slot = np.zeros(n + 1, dtype=np.int64)
        for s, cid in cpm_of_slot.items():
            self._cpm_to_slot[cid] = s
        self._slot_cpm = {s: cid for s, cid in cpm_of_slot.items()}
        for fname, grid in self._field_grid.items():
            self._write_field(fname, grid)
        self._refresh_labels()

    def _refresh_labels(self):
        nx, ny, nzl = self._lat_dims
        snap = np.asarray(self._world.snapshot(), dtype=np.int64).reshape((nx, ny, nzl), order="F")
        nz = self._dims[2]
        cpm = snap[:, :, :nz]
        if self._ceiling:
            cpm = np.where(cpm == self._ceil_cpm, 0, cpm)
        self._slot_labels_full = self._cpm_to_slot[cpm]

    def _write_field(self, fname, grid):
        if fname not in self._chemo_fields:
            return
        idx = self._chemo_fields.index(fname)
        g = np.asarray(grid, dtype=float)
        nx, ny, nzl = self._lat_dims
        full = np.zeros((nx, ny, nzl))
        full[:, :, : g.shape[2]] = g
        self._world.set_field(idx, full.flatten(order="F"))

    # ------------------------------------------------------------------ spawning
    def _place(self, typ, open_mask, field_layer):
        """Source ``new_immune_cell_by_type``: up to (#medium pixels) attempts, each a
        uniformly drawn medium pixel of the immune layer; a draw counts as SAMPLED if the
        seed patch fits inside the domain edge and is open; stop after
        ``int(nx*ny*sample_frac)`` sampled sites; keep the sampled site with the highest
        target-field value (ties -> the later sample, as ``>=``). Returns (x, y) | None."""
        nx, ny = open_mask.shape
        med = np.flatnonzero(self._slot_labels_full[:, :, self._spawn_layer].ravel() == 0)
        if med.size == 0:
            return None
        n_frac = int(nx * ny * self._spawn_frac) or med.size
        side = self._seed_side
        best, best_c = None, -np.inf
        sampled, remaining = 0, med.size
        chunk = max(256, 4 * n_frac)
        while remaining > 0 and sampled < n_frac:
            take = min(chunk, remaining)
            draws = med[self._rng.integers(0, med.size, size=take)]
            xi, yi = np.unravel_index(draws, (nx, ny))
            ok = (xi + side < nx) & (yi + side < ny)
            ok[ok] &= open_mask[xi[ok], yi[ok]]
            v = np.flatnonzero(ok)
            need = n_frac - sampled
            if v.size >= need:
                v = v[:need]
                remaining = 0
            else:
                remaining -= take
            if v.size:
                cv = field_layer[xi[v], yi[v]] if field_layer is not None else np.zeros(v.size)
                m = float(cv.max())
                if m >= best_c:
                    j = v[np.flatnonzero(cv == m)[-1]]
                    best, best_c = (int(xi[j]), int(yi[j])), m
                sampled += v.size
        return best

    def _open_mask(self):
        """open[x, y] -> the side x side patch at (x..x+side-1, y..) in the immune layer
        holds no cell (CC3D checks cell_field[x, y, 1] for the patch)."""
        layer = self._slot_labels_full[:, :, self._spawn_layer]
        occ = (layer > 0).astype(np.int32)
        side = self._seed_side
        nx, ny = occ.shape
        acc = np.zeros((nx, ny), dtype=np.int32)
        for dx in range(side):
            for dy in range(side):
                sh = np.zeros_like(occ)
                sh[: nx - dx, : ny - dy] = occ[dx:, dy:]
                acc += sh
        return acc == 0

    def _do_spawns(self, spawns):
        failed = {}
        if not spawns:
            return failed
        extra = []
        open_mask = self._open_mask()
        side = self._seed_side
        z = self._spawn_layer
        for typ in sorted(spawns):
            n = int(spawns[typ])
            fname = self._spawn_field.get(typ)
            g = self._field_grid.get(fname) if fname else None
            layer = np.asarray(g)[:, :, z] if g is not None else None
            for _ in range(n):
                pos = self._place(typ, open_mask, layer)
                if pos is None:
                    failed[typ] = failed.get(typ, 0) + 1
                    continue
                x, y = pos
                k = self._next_spawn.get(typ, 0)
                self._next_spawn[typ] = k + 1
                s = self._new_slot(f"{typ}.{k}", typ)
                extra.append((s, [x, y, z, x + side, y + side, z + 1]))
                open_mask[max(0, x - side + 1): x + side, max(0, y - side + 1): y + side] = False
                self._slot_labels_full[x: x + side, y: y + side, z] = s
        if extra:
            # the new seed blocks are already painted into _slot_labels_full, and the new
            # slots are alive: rebuilding from the label grid places them.
            self._build_world()
        return failed

    # ------------------------------------------------------------------ update
    def inputs(self):
        ports = super().inputs()
        ports.update({"spawns": "map[integer]", "removals": "list[string]"})
        return ports

    def outputs(self):
        ports = super().outputs()
        ports.update({"label_grid": "overwrite[node]", "cell_table": "overwrite[node]",
                      "spawn_failed": "overwrite[map[integer]]"})
        return ports

    def update(self, inputs, interval):
        fg = inputs.get("field_grid") or {}
        if fg:
            self._field_grid = {k: np.asarray(v) for k, v in fg.items()}

        # (a) fates: type switches (frozen footprint unchanged)
        for bid, new_type in (inputs.get("fates") or {}).items():
            s = self._id_slot.get(str(bid))
            if s is None or not self._slot_alive[s]:
                continue
            self._slot_type[s] = str(new_type)
            self._slot_bucket[s] = (self._K - 1) if str(new_type) in self._chemo_types else None
            self._world.set_cell_type(int(self._slot_cpm[s]), int(self._tag_of_slot(s)))

        # (b) removals (immune outflow) + deaths
        gone = [str(b) for b in (inputs.get("removals") or [])]
        gone += [str(e.get("cell_id") if isinstance(e, dict) else e) for e in (inputs.get("deaths") or [])]
        rm = []
        for bid in gone:
            s = self._id_slot.get(bid)
            if s is not None and self._slot_alive[s]:
                self._slot_alive[s] = False
                rm.append(int(self._slot_cpm[s]))
        if rm:
            self._world.remove_cells(rm)
            self._refresh_labels()

        # (c) recruitment placements (rebuilds the World if any succeed)
        failed = self._do_spawns(inputs.get("spawns") or {})

        # (d) authoritative fields -> engine (chemotaxis only) + saturating re-bucketing
        for fname in self._chemo_fields:
            if fname in self._field_grid:
                self._write_field(fname, self._field_grid[fname])
        self._rebucket()

        # (e) Metropolis sweeps
        self._world.step(self._mcs)
        self._refresh_labels()
        return self._emit(failed)

    def _rebucket(self):
        if not self._chemo_types:
            return
        coms = self._world.cell_coms()
        for t, specs in self._chemo_types.items():
            if not any(c.get("saturating", True) for c in specs):
                continue
            fname = specs[0]["field"]
            g = self._field_grid.get(fname)
            for s in range(1, len(self._slot_ids)):
                if not self._slot_alive[s] or self._slot_type[s] != t:
                    continue
                cid = self._slot_cpm[s]
                if g is not None:
                    cx, cy, cz = coms[cid]
                    c = float(g[int(cx) % g.shape[0], int(cy) % g.shape[1], min(int(cz), g.shape[2] - 1)])
                else:
                    c = 0.0
                f = 1.0 / (1.0 + max(c, 0.0))
                k = min(self._K - 1, int(f * self._K))
                if k != self._slot_bucket[s]:
                    self._slot_bucket[s] = k
                    self._world.set_cell_type(int(cid), int(self._bucket_tag[(t, k)]))

    # ------------------------------------------------------------------ emit
    def _static_layers(self, lab):
        """Layers whose every voxel belongs to a frozen cell never change (the source's
        frozen epithelial sheet); their in-layer face contacts are computed once."""
        frozen = np.array([t in self._frozen for t in self._slot_type], dtype=bool)
        return [z for z in range(lab.shape[2]) if (lab[:, :, z] > 0).all() and frozen[lab[:, :, z]].all()]

    def _pairs(self, a, b):
        a = a.ravel(); b = b.ravel()
        m = (a != b) & (a > 0) & (b > 0)
        return a[m], b[m]

    def _layer_pairs(self, plane):
        out_a, out_b = [], []
        for ax in (0, 1):
            if self._xy_periodic:
                a, b = self._pairs(plane, np.roll(plane, -1, axis=ax))
            else:
                v = np.moveaxis(plane, ax, 0)
                a, b = self._pairs(v[:-1], v[1:])
            out_a.append(a); out_b.append(b)
        return np.concatenate(out_a), np.concatenate(out_b)

    def _face_surfaces(self, lab, types_idx, n_types):
        """slot x type face-contact counts (CC3D NeighborTracker: first-order neighbours,
        periodic in x/y when the slab is, none across the z faces, medium excluded)."""
        n = len(self._slot_ids)
        size = n * n_types
        if getattr(self, "_static", None) is None:
            self._static = {"layers": self._static_layers(lab)}
            sa, sb = [], []
            for z in self._static["layers"]:
                a, b = self._layer_pairs(lab[:, :, z])
                sa.append(a); sb.append(b)
            self._static["a"] = np.concatenate(sa) if sa else np.zeros(0, np.int64)
            self._static["b"] = np.concatenate(sb) if sb else np.zeros(0, np.int64)
        pa, pb = [self._static["a"]], [self._static["b"]]
        for z in range(lab.shape[2]):
            if z not in self._static["layers"]:
                a, b = self._layer_pairs(lab[:, :, z])
                pa.append(a); pb.append(b)
        for z in range(lab.shape[2] - 1):
            a, b = self._pairs(lab[:, :, z], lab[:, :, z + 1])
            pa.append(a); pb.append(b)
        a = np.concatenate(pa); b = np.concatenate(pb)
        acc = np.bincount(a * n_types + types_idx[b], minlength=size)[:size].astype(np.float64)
        acc += np.bincount(b * n_types + types_idx[a], minlength=size)[:size]
        return acc.reshape(n, n_types)

    def _emit(self, failed):
        lab = self._slot_labels_full
        n = len(self._slot_ids)
        names = [t for t in self._base_tag if t != MEDIUM]
        name_idx = {t: i for i, t in enumerate(names)}
        types_arr = np.array(self._slot_type, dtype=object)
        tidx = np.array([name_idx.get(t, 0) for t in self._slot_type], dtype=np.int64)
        surf = self._face_surfaces(lab, tidx, len(names))
        vol = np.bincount(lab.ravel(), minlength=n).astype(float)[:n]
        alive = np.array(self._slot_alive, dtype=bool)
        surface = {t: surf[:n, i].copy() for t, i in name_idx.items()}
        table = {"ids": list(self._slot_ids), "types": types_arr, "alive": alive,
                 "vol": vol, "surface": surface}
        label_grid = {"labels": lab.copy(), "ids": list(self._slot_ids), "types": types_arr}
        out = {"label_grid": label_grid, "cell_table": table, "spawn_failed": failed,
               "lineage": {}, "footprints": {}, "neighbors": {}, "shared_surface_by_type": {}}
        if self._emit_maps:
            coms = self._world.cell_coms()
            types, pos, sizes, alv = {}, {}, {}, {}
            for s in range(1, n):
                if not self._slot_alive[s]:
                    continue
                bid = self._slot_ids[s]
                t = self._slot_type[s]
                types[bid] = t
                alv[bid] = True
                if t not in self._frozen:
                    c = coms[self._slot_cpm[s]]
                    pos[bid] = [float(c[0]), float(c[1]), float(c[2])]
                    sizes[bid] = float(vol[s])
            out.update({"types": types, "positions": pos, "sizes": sizes, "alive": alv})
        else:
            out.update({"types": {}, "positions": {}, "sizes": {}, "alive": {}})
        return out
