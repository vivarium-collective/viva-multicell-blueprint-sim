"""Divergence render + drift metric for the divergence_compare composite.

The composite runs four sub-sims off the shared blueprint — CPM / vertex / munk each ALONE
(uncoupled), and the full tri-coupled consensus — into separate (namespaced) stores. These two
terminal nodes read all four off those stores:

* :class:`DivergenceRenderStep` — the same 3x2 overlay the monolith wrote: top row each paradigm
  alone, bottom row the same three inside the coupled consensus (each column one paradigm,
  standalone vs coupled), coloured by cell type.
* :class:`DivergenceMetricsStep` — the ``cpm_vs_coupled_drift`` readout (mean CPM-alone vs
  CPM-coupled centroid distance) + ``n_cells``.
"""
from __future__ import annotations

import base64
import io
import json
import math

import numpy as np

from process_bigraph import Step
from .._workspace import assets_path
from ..compile.base import sorted_cell_ids


def _bid_type_from_footprints(*foots) -> dict:
    out = {}
    for foot in foots:
        for bid, fp in (foot or {}).items():
            if isinstance(fp, dict) and fp.get("type") is not None:
                out.setdefault(str(bid), fp.get("type"))
    return out


class DivergenceMetricsStep(Step):
    """CPM-alone vs CPM-coupled centroid drift + cell count."""

    config_schema = {}

    def inputs(self):
        return {"solo_cpm_positions": "map[list[float]]", "tri_cpm_positions": "map[list[float]]"}

    def outputs(self):
        return {"cpm_vs_coupled_drift": "overwrite[float]", "n_cells": "overwrite[integer]"}

    def update(self, inputs):
        a = inputs.get("solo_cpm_positions") or {}
        b = inputs.get("tri_cpm_positions") or {}
        ks = set(a) & set(b)
        if not ks:
            return {"cpm_vs_coupled_drift": 0.0, "n_cells": len(a or b)}
        drift = float(np.mean([math.hypot(a[k][0] - b[k][0], a[k][1] - b[k][1]) for k in sorted_cell_ids(ks)]))
        return {"cpm_vs_coupled_drift": drift, "n_cells": len(ks)}


class DivergenceRenderStep(Step):
    """Renders the 3x2 standalone-vs-coupled overlay HTML (module docstring)."""

    config_schema = {
        "blueprint": "string",
        "cpm_res": {"_type": "integer", "_default": 3},
        "out_path": "string",
        "render_every": {"_type": "integer", "_default": 1},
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
        self._every = max(1, int(self.config.get("render_every", 1) or 1))
        self._out = assets_path(self.config.get("out_path"), "divergence_compare.html")
        self._frames: list[dict] = []
        self._uris: list[str] = []
        self._gif: list = []
        self._step = 0
        self._last_sig = None

    def inputs(self):
        return {
            "solo_cpm_labels": "list[integer]", "solo_cpm_to_bid": "map[string]",
            "solo_vertex_footprints": "map[node]", "solo_munk_footprints": "map[node]",
            "tri_cpm_labels": "list[integer]", "tri_cpm_to_bid": "map[string]",
            "tri_vertex_footprints": "map[node]", "tri_munk_footprints": "map[node]",
        }

    def outputs(self):
        return {"n_frames": "overwrite[integer]"}

    def update(self, inputs):
        scl = inputs.get("solo_cpm_labels") or []
        tcl = inputs.get("tri_cpm_labels") or []
        # hash the FULL label fields: the grid corner is constant while the interior evolves,
        # so a prefix signature would wrongly dedupe every step after the first.
        sig = (hash(np.asarray(scl, np.int64).tobytes()), hash(np.asarray(tcl, np.int64).tobytes()))
        if (not scl and not tcl) or sig == self._last_sig:
            return {"n_frames": len(self._uris)}
        self._last_sig = sig
        step = self._step
        self._step += 1
        if step % self._every != 0:
            return {"n_frames": len(self._uris)}
        self._frames.append({
            "solo_labels": np.asarray(scl, int),
            "solo_cpm_to_bid": {int(k): v for k, v in (inputs.get("solo_cpm_to_bid") or {}).items()},
            "solo_vfoot": inputs.get("solo_vertex_footprints") or {},
            "solo_mfoot": inputs.get("solo_munk_footprints") or {},
            "tri_labels": np.asarray(tcl, int),
            "tri_cpm_to_bid": {int(k): v for k, v in (inputs.get("tri_cpm_to_bid") or {}).items()},
            "tri_vfoot": inputs.get("tri_vertex_footprints") or {},
            "tri_mfoot": inputs.get("tri_munk_footprints") or {},
            "idx": step,
        })
        try:
            self._write_overlay()
        except Exception:  # pragma: no cover
            pass
        return {"n_frames": len(self._uris)}

    def _colors(self):
        from ..viz._common import state_color
        tset = set()
        for g in self._frames:
            tset |= set(_bid_type_from_footprints(g["solo_vfoot"], g["solo_mfoot"],
                                                  g["tri_vfoot"], g["tri_mfoot"]).values())
        names = sorted(t for t in tset if t)
        return names, {t: state_color(t, i) for i, t in enumerate(names)}

    def _draw_cpm(self, ax, labels, cpm_to_bid, bt, colmap):
        from matplotlib.colors import to_rgb
        if labels.size < self.nx * self.ny:
            return
        grid = labels[: self.nx * self.ny].reshape(self.ny, self.nx)
        rgb = np.ones((self.ny, self.nx, 3))
        for cpmid in np.unique(grid):
            if cpmid == 0:
                continue
            col = colmap.get(bt.get(str(cpm_to_bid.get(int(cpmid)))), "#999999")
            rgb[grid == cpmid] = to_rgb(col)
        ax.imshow(rgb, origin="lower", extent=[0, self.W, 0, self.H],
                  interpolation="nearest", zorder=0)

    def _draw_polys(self, ax, foot, bt, colmap):
        from matplotlib.colors import to_rgb
        from matplotlib.patches import Polygon as MplPoly
        for bid, fp in (foot or {}).items():
            xy = fp.get("xy") if isinstance(fp, dict) else None
            if xy and len(xy) >= 3:
                col = colmap.get(bt.get(str(bid)), "#999999")
                ax.add_patch(MplPoly(np.array(xy, float), closed=True,
                                     facecolor=(*to_rgb(col), 0.9), edgecolor="#28282899", lw=0.5))

    def _write_overlay(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.gridspec import GridSpec
        from PIL import Image

        _, colmap = self._colors()
        for g in self._frames[len(self._uris):]:
            bt = _bid_type_from_footprints(g["solo_vfoot"], g["solo_mfoot"],
                                           g["tri_vfoot"], g["tri_mfoot"])
            fig = plt.figure(figsize=(10.2, 7.1), dpi=128)
            gs = GridSpec(2, 3, hspace=0.20, wspace=0.08)
            axes = [[fig.add_subplot(gs[r, c]) for c in range(3)] for r in range(2)]
            for row in axes:
                for ax in row:
                    ax.set_xlim(0, self.W); ax.set_ylim(0, self.H)
                    ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
            titles = [["CPM · alone", "Vertex · alone", "Center-based · alone"],
                      ["CPM · coupled", "Vertex · coupled", "Center-based · coupled"]]
            for r in range(2):
                for c in range(3):
                    axes[r][c].set_title(titles[r][c], fontsize=9.5, color="#333")
            self._draw_cpm(axes[0][0], g["solo_labels"], g["solo_cpm_to_bid"], bt, colmap)
            self._draw_polys(axes[0][1], g["solo_vfoot"], bt, colmap)
            self._draw_polys(axes[0][2], g["solo_mfoot"], bt, colmap)
            self._draw_cpm(axes[1][0], g["tri_labels"], g["tri_cpm_to_bid"], bt, colmap)
            self._draw_polys(axes[1][1], g["tri_vfoot"], bt, colmap)
            self._draw_polys(axes[1][2], g["tri_mfoot"], bt, colmap)
            fig.suptitle(f"Same initial state, four ways · step {g['idx']}  "
                         f"(top: each paradigm alone — bottom: the coupled consensus)",
                         fontsize=10.5, y=0.99)
            raw = io.BytesIO(); fig.savefig(raw, format="png", bbox_inches="tight", dpi=128)
            plt.close(fig)
            self._uris.append("data:image/png;base64," + base64.b64encode(raw.getvalue()).decode())
            raw.seek(0); im = Image.open(raw).convert("RGB"); w, h = im.size
            if w > 980:
                im = im.resize((980, int(h * 980 / w)), Image.LANCZOS)
            self._gif.append(im)

        frames_js = ",".join(json.dumps(u) for u in self._uris)
        gif_uri = ""
        if self._gif:
            gbuf = io.BytesIO()
            self._gif[0].save(gbuf, format="GIF", save_all=True, append_images=self._gif[1:],
                              duration=240, loop=0, optimize=True)
            gif_uri = "data:image/gif;base64," + base64.b64encode(gbuf.getvalue()).decode()
        names, colmap2 = self._colors()
        legend = "".join(
            f'<span class="k"><span class="d" style="background:{colmap2[t]}"></span>{t}</span>'
            for t in names)
        self._out.parent.mkdir(parents=True, exist_ok=True)
        self._out.write_text(f"""<!doctype html><html><head><meta charset="utf-8"><title>Divergence — same init, four ways</title>
<style>body{{font-family:-apple-system,sans-serif;margin:16px;max-width:1040px;color:#1b1b1f}}
#img{{width:min(1000px,100%);border:1px solid #ddd;border-radius:6px}}
.banner{{background:#f4f6ff;border:1px solid #d6ddf5;border-radius:8px;padding:8px 12px;font-size:14px;margin-bottom:10px}}
.k{{display:inline-block;margin-right:14px;font-size:13px}}.d{{display:inline-block;width:11px;height:11px;border-radius:2px;vertical-align:middle;margin-right:4px}}
button{{padding:5px 14px;border:1px solid #ccc;border-radius:6px;background:#f6f6f8;cursor:pointer}}</style></head>
<body><h2>Same initial state, four ways — how the paradigms diverge</h2>
<div class="banner"><b>Top row</b>: CPM, vertex and center-based each simulated <b>alone</b> (uncoupled). <b>Bottom row</b>: the same three paradigms inside the <b>tri-coupled consensus</b>. Each column is one paradigm — standalone vs coupled.</div>
<p>All six panels start from the identical initial cells (coloured by cell type). Watch the top row drift apart while the bottom row stays mutually registered.</p>
<p><b>Cell types:</b> {legend}</p>
<img id="img"><div style="margin-top:8px"><button id="play">Play</button>
<input id="sl" type="range" min="0" max="{max(len(self._uris)-1,0)}" value="0" style="width:420px;vertical-align:middle">
<a href="{gif_uri}" download="divergence-compare.gif" style="margin-left:14px;padding:5px 14px;border:1px solid #ccc;border-radius:6px;background:#f6f6f8;text-decoration:none;color:inherit;font-size:14px">⬇ GIF</a></div>
<script>var F=[{frames_js}],i=0,t=null,im=document.getElementById('img'),sl=document.getElementById('sl'),b=document.getElementById('play');
function show(k){{i=((k%F.length)+F.length)%F.length;im.src=F[i];sl.value=i;}}
sl.oninput=e=>{{stop();show(+e.target.value);}};function stop(){{if(t){{clearInterval(t);t=null;b.textContent='Play';}}}}
b.onclick=()=>{{if(t)stop();else{{t=setInterval(()=>show(i+1),240);b.textContent='Pause';}}}};show(0);</script>
</body></html>""", encoding="utf-8")
