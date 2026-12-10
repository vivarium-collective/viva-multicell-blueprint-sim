"""TriRenderStep — the tri-coupled composite's terminal overlay renderer.

A faithful re-expression of the monolithic ``TriCoupledProcess._write_overlay``: it
accumulates each step's geometry off the shared stores (the CPM label field + its
id->blueprint-id map, and the vertex + munk footprints) and writes the same
self-contained overlay HTML — four panels (CPM voxel raster, vertex polygons,
center-based discs, and a coupled overlay of all three) coloured by cell type, with
an inline flipbook player and a downloadable GIF — to
``reports/assets/<overlay_out>.html``.

It is a terminal Step (its ``n_frames`` output is a bookkeeping store, wired only so
the scheduler runs it); nothing downstream reads it. Rendering is wrapped so a missing
matplotlib/PIL or a transient draw error never breaks the simulation.
"""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import numpy as np

from process_bigraph import Step

from .tri_coupled import _resolve_blueprint


class TriRenderStep(Step):
    """Renders the tri-coupled overlay HTML from the shared geometry stores (module docstring)."""

    config_schema = {
        "blueprint": "string",
        "cpm_res": {"_type": "integer", "_default": 3},
        "out_path": "string",   # absolute path to write the overlay HTML to
    }

    def __init__(self, config=None, core=None):
        super().__init__(config, core)
        bp = _resolve_blueprint(self.config.get("blueprint"))
        ext = (dict(bp.domain).get("extent_um") or [50.0, 50.0])
        self.RES = int(self.config.get("cpm_res", 3))
        self.W, self.H = float(ext[0]), float(ext[1])
        self.nx, self.ny = int(self.W * self.RES), int(self.H * self.RES)
        self._out = Path(str(self.config.get("out_path")
                             or (Path("workspace/reports/assets") / "tri_coupled.html")))
        self._frames: list[dict] = []     # accumulated per-step geometry
        self._frame_imgs: list[str] = []  # cached per-frame PNG data-URIs
        self._gif_frames: list = []       # cached PIL frames for the GIF
        self._last_sig = None             # dedupe guard against re-fires within a step

    def inputs(self):
        return {
            "cpm_labels": "list[integer]",
            "cpm_to_bid": "map[string]",
            "vertex_footprints": "map[node]",
            "munk_footprints": "map[node]",
        }

    def outputs(self):
        return {"n_frames": "overwrite[integer]"}

    @staticmethod
    def _bid_type(vfoot, mfoot):
        """bid(str) -> type, from the footprint dicts (vertex first, munk fills gaps)."""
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
        types_sorted = sorted(tset)
        return types_sorted, {t: state_color(t, i) for i, t in enumerate(types_sorted)}

    def update(self, inputs):
        labels = inputs.get("cpm_labels") or []
        vfoot = inputs.get("vertex_footprints") or {}
        mfoot = inputs.get("munk_footprints") or {}
        cpm_to_bid = {int(k): v for k, v in (inputs.get("cpm_to_bid") or {}).items()}
        # Nothing to draw before the CPM twin has initialised; dedupe re-fires within a step.
        # Hash the FULL label field: the grid corner is constant while the interior evolves,
        # so a prefix signature would wrongly dedupe every step after the first.
        sig = hash(np.asarray(labels, np.int64).tobytes())
        if not labels or sig == self._last_sig:
            return {"n_frames": len(self._frames)}
        self._last_sig = sig
        self._frames.append({
            "labels": np.asarray(labels, int), "cpm_to_bid": cpm_to_bid,
            "vfoot": vfoot, "mfoot": mfoot, "bt": self._bid_type(vfoot, mfoot),
        })
        try:
            self._write_overlay()
        except Exception:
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

        _, colors = self._type_colors()

        # render each new frame once (cached) — writing every step stays O(n) total.
        for g in self._frames[len(self._frame_imgs):]:
            bt, cpm_to_bid = g["bt"], g["cpm_to_bid"]

            def col(bid):
                return colors.get(bt.get(str(bid)), "#999999")

            fig = plt.figure(figsize=(9.6, 6.4), dpi=128)
            gs = GridSpec(2, 3, height_ratios=[1.0, 1.25], hspace=0.26, wspace=0.10)
            axc, axv, axm = (fig.add_subplot(gs[0, k]) for k in range(3))
            axo = fig.add_subplot(gs[1, 1])
            for ax in (axc, axv, axm, axo):
                ax.set_xlim(0, self.W); ax.set_ylim(0, self.H)
                ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
            for ax, ttl in ((axc, "CPM · voxel"), (axv, "Vertex · polygon"),
                            (axm, "Center-based · disc"), (axo, "Coupled overlay")):
                ax.set_title(ttl, fontsize=9.5, color="#333")
            # CPM: type raster (voxels coloured by the cell's TYPE), on its panel + overlay
            lab = g["labels"]
            if lab.size >= self.nx * self.ny:
                grid = lab[: self.nx * self.ny].reshape(self.ny, self.nx)
                rgb = np.ones((self.ny, self.nx, 3))
                for cpmid in np.unique(grid):
                    if cpmid == 0:
                        continue
                    rgb[grid == cpmid] = to_rgb(col(cpm_to_bid.get(int(cpmid))))
                for ax in (axc, axo):
                    ax.imshow(rgb, origin="lower", extent=[0, self.W, 0, self.H],
                              interpolation="nearest", zorder=0)
            # Vertex: type-filled polygons on its panel; dark outline on the overlay
            for bid, fp in (g["vfoot"] or {}).items():
                xy = fp.get("xy") if isinstance(fp, dict) else None
                if xy and len(xy) >= 3:
                    poly = np.array(xy, float)
                    axv.add_patch(MplPoly(poly, closed=True, facecolor=(*to_rgb(col(bid)), 0.9),
                                          edgecolor="#28282899", lw=0.5, zorder=1))
                    axo.add_patch(MplPoly(poly, closed=True, fill=False, edgecolor="#111111",
                                          lw=1.3, zorder=3))
            # Center-based: type-filled discs on its panel; dashed ring on the overlay
            for bid, fp in (g["mfoot"] or {}).items():
                xy = fp.get("xy") if isinstance(fp, dict) else None
                if xy and len(xy) >= 3:
                    poly = np.array(xy, float)
                    axm.add_patch(MplPoly(poly, closed=True, facecolor=(*to_rgb(col(bid)), 0.9),
                                          edgecolor="#28282899", lw=0.5, zorder=1))
                    axo.add_patch(MplPoly(poly, closed=True, fill=False, edgecolor="#7b2d8e",
                                          lw=1.0, ls=(0, (2, 1)), zorder=4))
            raw = io.BytesIO(); fig.savefig(raw, format="png", bbox_inches="tight", dpi=128)
            plt.close(fig)
            self._frame_imgs.append("data:image/png;base64," + base64.b64encode(raw.getvalue()).decode())
            raw.seek(0)
            im = Image.open(raw).convert("RGB")
            w, h = im.size
            if w > 640:
                im = im.resize((640, int(h * 640 / w)), Image.LANCZOS)
            self._gif_frames.append(im)

        imgs = self._frame_imgs
        frames_js = ",".join(json.dumps(u) for u in imgs)
        gif_uri = ""
        if self._gif_frames:
            gbuf = io.BytesIO()
            self._gif_frames[0].save(gbuf, format="GIF", save_all=True,
                                     append_images=self._gif_frames[1:],
                                     duration=200, loop=0, optimize=True)
            gif_uri = "data:image/gif;base64," + base64.b64encode(gbuf.getvalue()).decode()
        types_sorted, colors2 = self._type_colors()
        legend = "".join(
            f'<span class="k"><span class="d" style="background:{colors2[t]}"></span>{t}</span>'
            for t in types_sorted)
        self._out.parent.mkdir(parents=True, exist_ok=True)
        self._out.write_text(f"""<!doctype html><html><head><meta charset="utf-8"><title>Tri-coupled</title>
<style>body{{font-family:-apple-system,sans-serif;margin:16px;background:#fff;color:#1b1b1f}}
#img{{width:min(860px,100%);height:auto;border:1px solid #ddd;border-radius:6px}}
.k{{display:inline-block;margin-right:14px;font-size:13px}}.d{{display:inline-block;width:11px;height:11px;border-radius:2px;vertical-align:middle;margin-right:4px}}
button{{padding:5px 14px;border:1px solid #ccc;border-radius:6px;background:#f6f6f8;cursor:pointer}}</style></head>
<body><h2>Tri-coupled composite</h2>
<p>The same cells rendered by all three mechanics paradigms, coloured by <b>cell type</b> (same palette as the stand-alone sims). <b>Vertex owns shape</b>, <b>munk owns position</b> (three-way consensus), <b>CPM owns area</b>. The <b>Coupled overlay</b> shows one set of cells with all three on top of each other: CPM fill, vertex outline, center-based ring.</p>
<p><b>Cell types:</b> {legend}</p>
<img id="img"><div style="margin-top:8px"><button id="play">Play</button>
<input id="sl" type="range" min="0" max="{len(imgs)-1}" value="0" style="width:420px;vertical-align:middle">
<a id="gif" href="{gif_uri}" download="tri-coupled.gif" style="margin-left:14px;padding:5px 14px;border:1px solid #ccc;border-radius:6px;background:#f6f6f8;text-decoration:none;color:inherit;font-size:14px">⬇ Download GIF</a></div>
<p class="k" style="color:#777;font-size:12px">The GIF above is embedded in this page — it plays inline when shared on Slack or email. The flipbook (Play) is interactive only in a browser.</p>
<script>var F=[{frames_js}],i=0,t=null,im=document.getElementById('img'),sl=document.getElementById('sl'),b=document.getElementById('play');
function show(k){{i=((k%F.length)+F.length)%F.length;im.src=F[i];sl.value=i;}}
sl.oninput=e=>{{stop();show(+e.target.value);}};function stop(){{if(t){{clearInterval(t);t=null;b.textContent='Play';}}}}
b.onclick=()=>{{if(t)stop();else{{t=setInterval(()=>show(i+1),200);b.textContent='Pause';}}}};show(0);</script>
</body></html>""")
