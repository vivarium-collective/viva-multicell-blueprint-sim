"""Per-cell metabolism->fate dynamics + rendering for the fateful-consensus composite.

The monolithic ``FatefulConsensusProcess`` ran the tri-coupled consensus itself and bolted a
per-cell :class:`~..model_format.adapters.coupled.CoupledCell` on top. Re-expressed as a
composite, the tri bigraph runs as its own nodes; these two add the subcellular layer on the
shared stores:

* :class:`FateDynamicsProcess` — each step, for every consensus cell, drives an SBML-ODE
  metabolism (A+B->C) whose rate is set by the cell's CPM-owned AREA and whose metabolite C pins
  a MaBoSS ``divide`` fate. Emits per-cell (C, divide) + the mean metabolite / committed fraction.
* :class:`FateRenderStep` — the fate-coloured consensus overlay (green metabolising -> amber
  building -> red committed), per cell.

So three tissue simulators + two sub-cellular simulators compose with a live
mechanics -> metabolism -> fate information flow — every scale the workspace can simulate.
"""
from __future__ import annotations

import base64
import io
import json

import numpy as np

from process_bigraph import Process, Step

from ..model_format.adapters.coupled import CoupledCell
from ..model_format.registry import ModelSpec

# metabolism (A+B->C) whose metabolite C pins a MaBoSS fate input (mode A). kf starts at 0 and
# is overwritten each step from the cell's CPM area, so tissue area drives the metabolic rate.
_COUPLED_SRC = {
    "models": {
        "metab": {"formalism": "ode",
                  "source": {"species": {"A": 1.2, "B": 1.2, "C": 0.0},
                             "reactions": [{"subs": ["A", "B"], "prds": ["C"],
                                            "kf": 0.0, "kb": 0.3}]},
                  "initial": {"A": 40.0, "B": 40.0, "C": 0.0}},
        "fate": {"formalism": "boolean",
                 "source": {"high_C": "high_C", "divide": "high_C"},
                 "initial": {"high_C": 0.0, "divide": 0.0}},
    },
    "couplings": [
        {"mode": "A", "from": "metab", "species": "C", "threshold": 14.0,
         "to": "fate", "input": "high_C"},
    ],
}
_AREA_TO_RATE = 0.0006   # kf0 = _AREA_TO_RATE * CPM_area  (mechanics -> metabolism)
_C_THRESHOLD = 14.0


def _new_coupled() -> CoupledCell:
    return CoupledCell(ModelSpec(formalism="coupled", source=_COUPLED_SRC), {})


class FateDynamicsProcess(Process):
    """Per-cell metabolism->fate driven by the CPM-owned area (see module docstring)."""

    config_schema = {}

    def __init__(self, config=None, core=None):
        super().__init__(config, core)
        self._fate: dict[str, CoupledCell] = {}

    def inputs(self):
        return {"vertex_footprints": "map[node]", "cpm_area": "map[float]"}

    def outputs(self):
        return {
            "mean_metabolite": "overwrite[float]",
            "committed_fraction": "overwrite[float]",
            "fate": "overwrite[map[list[float]]]",   # bid -> [C, divide] (for the render)
        }

    def update(self, inputs, interval=1):
        vfoot = inputs.get("vertex_footprints") or {}
        areas = inputs.get("cpm_area") or {}
        if not vfoot:
            return {"mean_metabolite": 0.0, "committed_fraction": 0.0, "fate": {}}
        cvals: list[float] = []
        committed = 0
        fate: dict[str, list] = {}
        for bid in vfoot:
            area = float(areas.get(str(bid), 0.0))
            fc = self._fate.get(str(bid))
            if fc is None:
                fc = self._fate[str(bid)] = _new_coupled()
            rr = getattr(fc.subs["metab"], "_rr", None)
            if rr is not None:                       # mechanics (area) -> metabolic rate
                try:
                    rr["kf0"] = _AREA_TO_RATE * area
                except Exception:
                    pass
            fc.step(1.0, {})
            am = fc.amounts()
            c = float(am.get("metab/C", 0.0))
            div = float(am.get("fate/divide", 0.0))
            fate[str(bid)] = [c, div]
            cvals.append(c)
            committed += int(div > 0.5)
        return {
            "mean_metabolite": float(np.mean(cvals)) if cvals else 0.0,
            "committed_fraction": float(committed / len(cvals)) if cvals else 0.0,
            "fate": fate,
        }


class FateRenderStep(Step):
    """The fate-coloured consensus overlay: each consensus polygon filled by its fate state."""

    config_schema = {
        "blueprint": "string",
        "out_path": "string",
    }

    def __init__(self, config=None, core=None):
        super().__init__(config, core)
        from pathlib import Path
        from .tri_coupled import _resolve_blueprint
        bp = _resolve_blueprint(self.config.get("blueprint"))
        ext = (dict(bp.domain).get("extent_um") or [50.0, 50.0])
        self.W, self.H = float(ext[0]), float(ext[1])
        self._out = Path(str(self.config.get("out_path")
                             or (Path("workspace/reports/assets") / "fateful_consensus.html")))
        self._frames: list[dict] = []
        self._imgs: list[str] = []
        self._gif: list = []
        self._last_sig = None

    def inputs(self):
        return {"vertex_footprints": "map[node]", "fate": "map[list[float]]"}

    def outputs(self):
        return {"n_frames": "overwrite[integer]"}

    def update(self, inputs):
        vfoot = inputs.get("vertex_footprints") or {}
        fate = inputs.get("fate") or {}
        if not vfoot or not fate:
            return {"n_frames": len(self._frames)}
        sig = tuple(sorted((b, round(v[0], 4), round(v[1], 2)) for b, v in fate.items()))
        if sig == self._last_sig:
            return {"n_frames": len(self._frames)}
        self._last_sig = sig
        frame = {}
        for bid, fp in vfoot.items():
            xy = fp.get("xy") if isinstance(fp, dict) else None
            if xy and len(xy) >= 3 and str(bid) in fate:
                c, div = fate[str(bid)]
                frame[str(bid)] = {"poly": [[float(x), float(y)] for x, y in xy],
                                   "C": float(c), "divide": float(div)}
        self._frames.append(frame)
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
        from PIL import Image

        def fate_color(c, div):
            t = max(0.0, min(1.0, c / max(_C_THRESHOLD, 1e-6)))
            if div > 0.5:
                return "#d62728"
            return (0.15 + 0.80 * t, 0.55 - 0.25 * t, 0.22)

        for frame in self._frames[len(self._imgs):]:
            fig, ax = plt.subplots(figsize=(6.6, 6.6), dpi=140)
            ax.set_xlim(0, self.W); ax.set_ylim(0, self.H); ax.set_aspect("equal")
            ax.set_xticks([]); ax.set_yticks([]); ax.set_facecolor("#fbfbfd")
            for sp in ax.spines.values():
                sp.set_edgecolor("#e3e3ea")
            for bid, cell in frame.items():
                col = fate_color(cell["C"], cell["divide"])
                ax.add_patch(MplPoly(np.asarray(cell["poly"]), closed=True,
                                     facecolor=col, alpha=0.5, edgecolor=col, lw=1.6))
            ax.text(0.015, 0.985, f"fateful consensus · step {len(self._imgs)} · {len(frame)} cells · "
                    "cell AREA → metabolism → fate", transform=ax.transAxes, va="top", ha="left",
                    fontsize=9.5, color="#333",
                    bbox=dict(boxstyle="round,pad=0.35", fc="white", ec="#ddd", alpha=0.9))
            raw = io.BytesIO(); fig.savefig(raw, format="png", bbox_inches="tight", dpi=140)
            plt.close(fig)
            self._imgs.append("data:image/png;base64," + base64.b64encode(raw.getvalue()).decode())
            raw.seek(0)
            im = Image.open(raw).convert("RGB"); w, h = im.size
            if w > 620:
                im = im.resize((620, int(h * 620 / w)), Image.LANCZOS)
            self._gif.append(im)

        frames_js = ",".join(json.dumps(u) for u in self._imgs)
        gif_uri = ""
        if self._gif:
            gbuf = io.BytesIO()
            self._gif[0].save(gbuf, format="GIF", save_all=True, append_images=self._gif[1:],
                              duration=240, loop=0, optimize=True)
            gif_uri = "data:image/gif;base64," + base64.b64encode(gbuf.getvalue()).decode()
        self._out.parent.mkdir(parents=True, exist_ok=True)
        self._out.write_text(f"""<!doctype html><html><head><meta charset="utf-8"><title>Fateful consensus</title>
<style>body{{font-family:-apple-system,sans-serif;margin:16px;max-width:900px;color:#1b1b1f}}
#img{{width:min(660px,100%);border:1px solid #ddd;border-radius:6px}}
button{{padding:5px 14px;border:1px solid #ccc;border-radius:6px;background:#f6f6f8;cursor:pointer}}</style></head>
<body><h2>Fateful consensus — every scale composed</h2>
<p><b>Composing:</b> CPM &oplus; vertex &oplus; munk (shape/position/area consensus tissue) &otimes; an
SBML-ODE metabolism &otimes; a MaBoSS fate network, per cell. The information flows top-down: each
cell's CPM-owned <b>area</b> sets its metabolic rate, the metabolite builds and pins the fate input,
and the fate commits the cell. Fill colour = fate state (green metabolising → amber building → red
committed).</p>
<img id="img"><div style="margin-top:8px"><button id="play">Play</button>
<input id="sl" type="range" min="0" max="{max(len(self._imgs)-1,0)}" value="0" style="width:420px;vertical-align:middle">
<a href="{gif_uri}" download="fateful-consensus.gif" style="margin-left:14px;padding:5px 14px;border:1px solid #ccc;border-radius:6px;background:#f6f6f8;text-decoration:none;color:inherit;font-size:14px">⬇ Download GIF</a></div>
<script>var F=[{frames_js}],i=0,t=null,im=document.getElementById('img'),sl=document.getElementById('sl'),b=document.getElementById('play');
function show(k){{i=((k%F.length)+F.length)%F.length;im.src=F[i];sl.value=i;}}
sl.oninput=e=>{{stop();show(+e.target.value);}};function stop(){{if(t){{clearInterval(t);t=null;b.textContent='Play';}}}}
b.onclick=()=>{{if(t)stop();else{{t=setInterval(()=>show(i+1),240);b.textContent='Pause';}}}};show(0);</script>
</body></html>""", encoding="utf-8")
