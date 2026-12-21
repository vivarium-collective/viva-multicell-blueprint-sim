"""Per-type model specs and the registry that resolves cell types to them."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class UnboundCellType(KeyError):
    """A cell type has no ModelSpec in the registry."""


@dataclass(frozen=True)
class Transport:
    """How one species crosses the membrane: reflect, cross, or transporter."""

    kind: str
    rate: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "rate": self.rate}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transport:
        return cls(kind=data["kind"], rate=float(data.get("rate", 0.0)))


@dataclass(frozen=True)
class ModelSpec:
    """Formalism-tagged model for one cell type."""

    formalism: str
    source: str | dict[str, Any]
    params: dict[str, Any] = field(default_factory=dict)
    membrane: dict[str, Transport] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "formalism": self.formalism,
            "source": self.source if isinstance(self.source, str) else dict(self.source),
            "params": dict(self.params),
            "membrane": {sp: tr.to_dict() for sp, tr in self.membrane.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ModelSpec:
        return cls(
            formalism=data["formalism"],
            source=data["source"],
            params=dict(data.get("params", {})),
            membrane={sp: Transport.from_dict(tr) for sp, tr in (data.get("membrane") or {}).items()},
        )


class Registry:
    """Maps cell type name to its ModelSpec."""

    def __init__(self, models: dict[str, ModelSpec]):
        self._models = dict(models)

    def to_dict(self) -> dict[str, Any]:
        return {name: spec.to_dict() for name, spec in self._models.items()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Registry:
        return cls({name: ModelSpec.from_dict(spec) for name, spec in data.items()})

    def get(self, type: str) -> ModelSpec:
        try:
            return self._models[type]
        except KeyError:
            raise UnboundCellType(type) from None
