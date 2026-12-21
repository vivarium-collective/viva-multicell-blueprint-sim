"""Scene: where cells sit in the domain and which type each one is."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml


@dataclass(frozen=True)
class CellSpec:
    type: str
    position: list[float]
    molecule_levels: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Scene:
    cells: dict[str, CellSpec]
    domain: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """The scene as plain data: what a submitted composite document carries."""
        return {
            "domain": dict(self.domain),
            "cells": {
                cell_id: {
                    "type": cell.type,
                    "position": list(cell.position),
                    "molecule_levels": dict(cell.molecule_levels),
                }
                for cell_id, cell in self.cells.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Scene:
        return cls(
            domain=dict(data.get("domain", {})),
            cells={
                cell_id: CellSpec(
                    type=raw["type"],
                    position=list(raw["position"]),
                    molecule_levels=dict(raw.get("molecule_levels", {})),
                )
                for cell_id, raw in data["cells"].items()
            },
        )

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False)

    @classmethod
    def from_yaml(cls, text: str) -> Scene:
        return cls.from_dict(yaml.safe_load(text))
