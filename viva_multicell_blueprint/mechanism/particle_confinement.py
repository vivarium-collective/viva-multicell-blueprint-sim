"""Smoldyn particle confinement + rendering for the particle-consensus composite.

The monolithic ``ParticleConsensusProcess`` ran the whole tri-coupled consensus itself
and bolted a Smoldyn sim on top. Re-expressed as a composite, the tri-coupled bigraph
(vertex/munk/CPM + consensus) already runs as its own nodes; these two add the
subcellular layer on top of the shared stores:

* :class:`ParticleConfinementProcess` — reads the consensus boundary (the vertex
  footprints) each step and advances an A+B<->C Smoldyn sim confined inside each cell,
  emitting the per-cell molecule positions + the confined fraction.
* :class:`ParticleRenderStep` — the same overlay the monolith wrote: the three mechanics
  paradigms rendering the shared cells (top row, by cell type) with the Smoldyn-in-
  consensus panel below.

The confining boundary is itself a composition — SHAPE from vertex, POSITION from the
munk-weighted consensus, AREA from CPM — so the molecules are bounded by a boundary three
tissue simulators agree on.
"""
from __future__ import annotations

import base64
import io
import json
import random

import numpy as np
from matplotlib.path import Path as MplPath

from process_bigraph import Process, Step

from ..particles import SmoldynRunner
from .bounded_particles import _rand_in_poly


def _polys_from_footprints(vfoot) -> dict:
    """{cid: [[x,y],...]} consensus-boundary polygons from the vertex footprints store."""
    out = {}
    for cid, fp in (vfoot or {}).items():
        xy = fp.get("xy") if isinstance(fp, dict) else None
        if xy and len(xy) >= 3:
            out[str(cid)] = [[float(x), float(y)] for x, y in xy]
    return out


class ParticleConfinementProcess(Process):
    """A Smoldyn A+B<->C sim confined inside each consensus cell (vertex boundary)."""

    config_schema = {
        "seed_per_cell": {"_type": "integer", "_default": 50},   # molecules (A+B) per cell
    }

    def __init__(self, config=None, core=None):
        super().__init__(config, core)
        self._prng = random.Random(0)
        self._seed_n = int(self.config.get("seed_per_cell", 50))
        self._runner = SmoldynRunner(spec=None)
        self._particles: dict[str, list] = {}   # cid -> [[species, x, y], ...] (internal)
        self._pstep = 0

    def inputs(self):
        return {"vertex_footprints": "map[node]"}   # the consensus boundary (vertex shape)

    def outputs(self):
        return {
            "n_particles": "overwrite[integer]",
            "confined_fraction": "overwrite[float]",
            "particles": "overwrite[map[list[list[float]]]]",   # cid -> [[x,y],...] for the render
        }

    def update(self, inputs, interval=1):
        polys = _polys_from_footprints(inputs.get("vertex_footprints"))
        if not polys:
            return {"n_particles": 0, "confined_fraction": 1.0, "particles": {}}
        # seed any cell we have not seen yet, inside its consensus polygon
        for cid, poly in polys.items():
            if cid not in self._particles:
                self._particles[cid] = _rand_in_poly(poly, self._seed_n, self._prng)
        # advance the confined Smoldyn sim in each consensus cell
        cells = {cid: {"poly": polys[cid], "parts": self._particles.get(cid, [])} for cid in polys}
        if self._runner.available() and cells:
            try:
                for cid, parts in self._runner.step(cells, self._pstep).items():
                    self._particles[cid] = parts
            except Exception as e:  # pragma: no cover
                print(f"  [smoldyn] consensus step {self._pstep}: {e}")
        self._pstep += 1
        # confinement fraction + render-friendly [x,y] positions
        inside = total = 0
        particles_out: dict[str, list] = {}
        for cid in polys:
            parts = self._particles.get(cid, [])
            particles_out[cid] = [[float(p[1]), float(p[2])] for p in parts]
            if not parts:
                continue
            path = MplPath(np.asarray(polys[cid]))
            for p in parts:
                total += 1
                inside += int(path.contains_point([p[1], p[2]]))
        return {
            "n_particles": int(sum(len(v) for v in particles_out.values())),
            "confined_fraction": float(inside / total) if total else 1.0,
            "particles": particles_out,
        }


class ParticleRenderStep(Step):
    """Renders the particle-consensus overlay from the shared stores (module docstring).

    Four panels: CPM voxel raster, vertex polygons, center-based discs (top, by cell type),
    and the Smoldyn molecules confined to the consensus boundary (below). Terminal Step: its
    ``n_frames`` output is bookkeeping so the scheduler runs it; rendering is wrapped so a
    missing matplotlib/PIL never breaks the simulation.
    """

    _PAL = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b",
            "#e377c2", "#17becf", "#bcbd22", "#7f7f7f"]

    config_schema = {
        "blueprint": "string",
        "cpm_res": {"_type": "integer", "_default": 3},
        "out_path": "string",
    }

    def __init__(self, config=None, core=None):
        super().__init__(config, core)
        from pathlib import Path
        from .tri_coupled import _resolve_blueprint
        bp = _resolve_blueprint(self.config.get("blueprint"))
        ext = (dict(bp.domain).get("extent_um") or [50.0, 50.0])
        self.RES = int(self.config.get("cpm_res", 3))
        self.W, self.H = float(ext[0]), float(ext[1])
        self.nx, self.ny = int(self.W * self.RES), int(self.H * self.RES)
        self._out = Path(str(self.config.get("out_path")
                             or (Path("workspace/reports/assets") / "particle_consensus.html")))
        self._frames: list[dict] = []
        self._imgs: list[str] = []
        self._gif: list = []
        self._last_sig = None

    def inputs(self):
        return {
            "cpm_labels": "list[integer]",
            "cpm_to_bid": "map[string]",
            "vertex_footprints": "map[node]",
            "munk_footprints": "map[node]",
            "particles": "map[list[list[float]]]",
        }

    def outputs(self):
        return {"n_frames": "overwrite[integer]"}

    @staticmethod
    def _bid_type(vfoot, mfoot):
        out = {}
        for foot in (vfoot, mfoot):
            for bid, fp in (foot or {}).items():
                if isinstance(fp, dict) and fp.get("type") is not None:
                    out.setdefault(str(bid), fp.get("type"))
        return out

    def _type_colors(self):
        from ..viz._common import state_color
        tset = set()
        for g in self._frames:
            tset |= {t for t in g["bt"].values() if t}
        names = sorted(tset)
        return names, {t: state_color(t, i) for i, t in enumerate(names)}

    def update(self, inputs):
        labels = inputs.get("cpm_labels") or []
        particles = inputs.get("particles") or {}
        # hash the FULL label field (the corner is constant; the interior evolves each step)
        # plus the molecule count, so frames accumulate once per step rather than deduping away.
        sig = (hash(np.asarray(labels, np.int64).tobytes()),
               sum(len(v) for v in particles.values()))
        if not labels or sig == self._last_sig:
            return {"n_frames": len(self._frames)}
        self._last_sig = sig
        vfoot = inputs.get("vertex_footprints") or {}
        mfoot = inputs.get("munk_footprints") or {}
        self._frames.append({
            "labels": np.asarray(labels, int),
            "cpm_to_bid": {int(k): v for k, v in (inputs.get("cpm_to_bid") or {}).items()},
            "vfoot": vfoot, "mfoot": mfoot, "particles": particles,
            "bt": self._bid_type(vfoot, mfoot),
        })
        try:
            self._write_overlay()
        except Exception:  # pragma: no cover
            pass
        return {"n_frames": len(self._frames)}

    def _write_overlay(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Polygon as MplPoly
        from matplotlib.gridspec import GridSpec
        from matplotlib.colors import to_rgb
        from PIL import Image

        _, type_colors = self._type_colors()

        for g in self._frames[len(self._imgs):]:
            bt, cpm_to_bid = g["bt"], g["cpm_to_bid"]

            def tcol(bid):
                return type_colors.get(bt.get(str(bid)), "#999999")

            fig = plt.figure(figsize=(9.6, 6.9), dpi=132)
            gs = GridSpec(2, 3, height_ratios=[1.0, 1.45], hspace=0.24, wspace=0.10)
            axc, axv, axm = (fig.add_subplot(gs[0, k]) for k in range(3))
            axp = fig.add_subplot(gs[1, 1])
            for ax in (axc, axv, axm, axp):
                ax.set_xlim(0, self.W); ax.set_ylim(0, self.H)
                ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
            for ax, ttl in ((axc, "CPM · voxel"), (axv, "Vertex · polygon"),
                            (axm, "Center-based · disc")):
                ax.set_title(ttl, fontsize=9.5, color="#333")
            lab = g["labels"]
            if lab.size >= self.nx * self.ny:
                grid = lab[: self.nx * self.ny].reshape(self.ny, self.nx)
                rgb = np.ones((self.ny, self.nx, 3))
                for cpmid in np.unique(grid):
                    if cpmid == 0:
                        continue
                    rgb[grid == cpmid] = to_rgb(tcol(cpm_to_bid.get(int(cpmid))))
                axc.imshow(rgb, origin="lower", extent=[0, self.W, 0, self.H],
                           interpolation="nearest", zorder=0)
            for bid, fp in (g["vfoot"] or {}).items():
                xy = fp.get("xy") if isinstance(fp, dict) else None
                if xy and len(xy) >= 3:
                    axv.add_patch(MplPoly(np.array(xy, float), closed=True,
                                          facecolor=(*to_rgb(tcol(bid)), 0.9),
                                          edgecolor="#28282899", lw=0.5))
            for bid, fp in (g["mfoot"] or {}).items():
                xy = fp.get("xy") if isinstance(fp, dict) else None
                if xy and len(xy) >= 3:
                    axm.add_patch(MplPoly(np.array(xy, float), closed=True,
                                          facecolor=(*to_rgb(tcol(bid)), 0.9),
                                          edgecolor="#28282899", lw=0.5))
            axp.set_facecolor("#fbfbfd")
            for sp in axp.spines.values():
                sp.set_edgecolor("#e3e3ea")
            npart = 0
            # particle panel: one colour per cell, points at the confined [x,y]
            pc_i = 0
            for cid, poly in _polys_from_footprints(g["vfoot"]).items():
                pc = self._PAL[pc_i % len(self._PAL)]; pc_i += 1
                arr = np.asarray(poly)
                axp.add_patch(MplPoly(arr, closed=True, facecolor=pc, alpha=0.08, edgecolor="none"))
                axp.add_patch(MplPoly(arr, closed=True, fill=False, edgecolor=pc, lw=1.6))
                pts = g["particles"].get(cid) or []
                if pts:
                    P = np.asarray(pts, float)
                    axp.scatter(P[:, 0], P[:, 1], s=10, c=pc, edgecolors="white", linewidths=0.25)
                    npart += len(pts)
            ncells = len(_polys_from_footprints(g["vfoot"]))
            axp.set_title(f"Smoldyn particles in consensus · step {len(self._imgs)} · "
                          f"{ncells} cells · {npart} molecules", fontsize=9.5, color="#333")
            raw = io.BytesIO(); fig.savefig(raw, format="png", bbox_inches="tight", dpi=132)
            plt.close(fig)
            self._imgs.append("data:image/png;base64," + base64.b64encode(raw.getvalue()).decode())
            raw.seek(0); im = Image.open(raw).convert("RGB"); w, h = im.size
            if w > 880:
                im = im.resize((880, int(h * 880 / w)), Image.LANCZOS)
            self._gif.append(im)

        frames_js = ",".join(json.dumps(u) for u in self._imgs)
        gif_uri = ""
        if self._gif:
            gbuf = io.BytesIO()
            self._gif[0].save(gbuf, format="GIF", save_all=True, append_images=self._gif[1:],
                              duration=220, loop=0, optimize=True)
            gif_uri = "data:image/gif;base64," + base64.b64encode(gbuf.getvalue()).decode()
        types_sorted, lcolors = self._type_colors()
        legend = "".join(
            f'<span class="k"><span class="d" style="background:{lcolors[t]}"></span>{t}</span>'
            for t in types_sorted)
        self._out.parent.mkdir(parents=True, exist_ok=True)
        self._out.write_text(f"""<!doctype html><html><head><meta charset="utf-8"><title>Particles in consensus</title>
<style>body{{font-family:-apple-system,sans-serif;margin:16px;max-width:980px;color:#1b1b1f}}
#img{{width:min(880px,100%);border:1px solid #ddd;border-radius:6px}}
.banner{{background:#f4f6ff;border:1px solid #d6ddf5;border-radius:8px;padding:8px 12px;font-size:14px;margin-bottom:10px}}
.k{{display:inline-block;margin-right:14px;font-size:13px}}.d{{display:inline-block;width:11px;height:11px;border-radius:2px;vertical-align:middle;margin-right:4px}}
button{{padding:5px 14px;border:1px solid #ccc;border-radius:6px;background:#f6f6f8;cursor:pointer}}</style></head>
<body><h2>Smoldyn particles in a consensus tissue</h2>
<div class="banner"><b>Composing  CPM &oplus; vertex &oplus; munk  (consensus boundary)  &otimes;  Smoldyn particles</b></div>
<p>The three mechanics paradigms each render the same cells (top row, coloured by <b>cell type</b>):
CPM voxels, vertex polygons, center-based discs. A Smoldyn sim (A+B&rightleftharpoons;C) then runs inside each
cell (below), confined to the boundary the three simulators agree on — vertex SHAPE, munk-consensus
POSITION, CPM AREA. Molecules reflect off that composed boundary.</p>
<p><b>Cell types:</b> {legend}</p>
<img id="img"><div style="margin-top:8px"><button id="play">Play</button>
<input id="sl" type="range" min="0" max="{max(len(self._imgs)-1,0)}" value="0" style="width:420px;vertical-align:middle">
<a href="{gif_uri}" download="particle-consensus.gif" style="margin-left:14px;padding:5px 14px;border:1px solid #ccc;border-radius:6px;background:#f6f6f8;text-decoration:none;color:inherit;font-size:14px">⬇ GIF</a></div>
<script>var F=[{frames_js}],i=0,t=null,im=document.getElementById('img'),sl=document.getElementById('sl'),b=document.getElementById('play');
function show(k){{i=((k%F.length)+F.length)%F.length;im.src=F[i];sl.value=i;}}
sl.oninput=e=>{{stop();show(+e.target.value);}};function stop(){{if(t){{clearInterval(t);t=null;b.textContent='Play';}}}}
b.onclick=()=>{{if(t)stop();else{{t=setInterval(()=>show(i+1),220);b.textContent='Pause';}}}};show(0);</script>
</body></html>""", encoding="utf-8")
