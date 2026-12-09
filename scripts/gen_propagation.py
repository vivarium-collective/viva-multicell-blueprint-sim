#!/usr/bin/env python3
"""Generate the Spec Propagation Map data file the workbench plugin serves.

Serializes :func:`viva_multicell_blueprint.compile.propagation.build_matrix` to
``viva_multicell_blueprint/spec_propagation_static/propagation.json``. The plugin is
import-light and cannot import the adapters at request time, so this committed JSON
is what the panel renders; re-run after changing the propagation table.

Usage:
    python scripts/gen_propagation.py            # write propagation.json
    python scripts/gen_propagation.py --check    # exit 1 if the committed file is stale
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from viva_multicell_blueprint.compile.propagation import build_matrix

OUT = (Path(__file__).resolve().parent.parent
       / "viva_multicell_blueprint" / "spec_propagation_static" / "propagation.json")


def _serialized() -> str:
    return json.dumps(build_matrix(), indent=2, sort_keys=False) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if the committed propagation.json differs from freshly generated")
    args = ap.parse_args(argv)

    fresh = _serialized()
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if current != fresh:
            print(f"STALE: {OUT} is out of date — run: python scripts/gen_propagation.py",
                  file=sys.stderr)
            return 1
        print(f"fresh: {OUT.name} matches the propagation table")
        return 0

    OUT.write_text(fresh, encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
