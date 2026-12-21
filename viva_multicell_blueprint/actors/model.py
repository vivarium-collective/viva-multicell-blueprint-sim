"""Actor data model: a cell described by its capabilities."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Actor:
    actor: str                 # stable id (reuse key)
    type_name: str             # cell: -> cell_types[].name;  field: the field name
    size: float | None = None  # -> cell_types[].target_size (cells only)
    kind: str = "cell"         # "cell" | "field"
    label: str = ""
    mobile: bool | None = None
    template: str | None = None
    adhesion: dict[str, float] = field(default_factory=dict)  # self|medium|default|<type_name>
    capabilities: list[dict] = field(default_factory=list)    # [{"verb": str, **params}]

    @classmethod
    def from_dict(cls, d: dict) -> "Actor":
        kind = d.get("kind", "cell")
        required = ("actor", "type_name") if kind == "field" else ("actor", "type_name", "size")
        for key in required:
            if key not in d:
                raise KeyError(f"Actor requires {key!r}")
        return cls(
            actor=d["actor"],
            type_name=d["type_name"],
            size=d.get("size"),
            kind=kind,
            label=d.get("label", ""),
            mobile=d.get("mobile"),
            template=d.get("template"),
            adhesion=dict(d.get("adhesion") or {}),
            capabilities=[dict(c) for c in d.get("capabilities") or []],
        )

    def to_dict(self) -> dict:
        out: dict = {"actor": self.actor}
        if self.kind != "cell":
            out["kind"] = self.kind
        if self.label:
            out["label"] = self.label
        out["type_name"] = self.type_name
        if self.size is not None:
            out["size"] = self.size
        if self.mobile is not None:
            out["mobile"] = self.mobile
        if self.template is not None:
            out["template"] = self.template
        if self.adhesion:
            out["adhesion"] = dict(self.adhesion)
        if self.capabilities:
            out["capabilities"] = [dict(c) for c in self.capabilities]
        return out
