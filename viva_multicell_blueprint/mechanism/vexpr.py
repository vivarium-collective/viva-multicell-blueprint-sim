"""Vectorized closed expression grammar (the slab engine's rate / secretion language).

A superset of :mod:`.rate_expr`, evaluated over **arrays of cells** at once instead of
one cell at a time, so a 10 000-cell tissue costs one numpy pass per rule per step.
No ``eval``/``exec``: expressions are parsed once into a whitelisted AST.

Names
  ``size``, ``c``                       per-cell / per-site arrays supplied by the caller
  ``field['n']``                         per-cell MEAN of field ``n`` over the cell's own
                                         voxels (CC3D ``amountSeenByCell/volume``)
  ``scalar['n']``                        per-cell derived scalar (e.g. ``resist``)
  ``neighbors.shared_surface['T']``      per-cell face-contact area with type ``T``
  ``neighbors.count['T']``               per-cell number of distinct ``T`` neighbours
  ``ode['n']``                           a value of the systemic ODE model (state, rule
                                         or parameter) -- a scalar
  ``env['n']``                           a scalar published by another process
                                         (field totals, nearby immune counts, ...)
  ``const['n']``                         a blueprint constant; a bare identifier is
                                         shorthand for ``const['n']``
Functions
  ``exp(x)``, ``min(a, b, ...)``, ``max(a, b, ...)`` (element-wise),
  ``hill(x, k)`` = x/(k+x),
  ``hilln(x, k, n)`` = 0 if x <= 0 else 1/(1+(k/x)^n)   (CC3D ``nCoVUtils.hill_equation``)
Operators ``+ - * / **``, unary ``-``/``+``, comparisons (-> 1.0/0.0).

A missing table key evaluates to 0.0 (an absent neighbour type has zero shared
surface; an ODE value not yet published is treated as 0), except ``const`` and
``ode``/``env`` lookups made with ``strict=True``.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field as _f
from typing import Any

import numpy as np

__all__ = ["VExprError", "VContext", "compile_vexpr", "names_used"]


class VExprError(ValueError):
    """Expression outside the closed grammar, or not evaluable."""


_PER_CELL_TABLES = {"field", "scalar"}
_SCALAR_TABLES = {"ode", "env", "const"}
_NEIGHBOR_TABLES = {"shared_surface", "count"}
_FUNCS = {"exp": (1, 1), "hill": (2, 2), "hilln": (3, 3), "min": (1, None), "max": (1, None)}
_BARE = {"size", "c"}
_RESERVED = _PER_CELL_TABLES | _SCALAR_TABLES | {"neighbors"} | set(_FUNCS) | _BARE


@dataclass
class VContext:
    """Arrays (length n) for per-cell quantities; plain floats for scalar tables."""
    n: int = 1
    size: Any = 1.0
    c: Any = 0.0
    field: dict = _f(default_factory=dict)
    scalar: dict = _f(default_factory=dict)
    shared_surface: dict = _f(default_factory=dict)
    count: dict = _f(default_factory=dict)
    ode: dict = _f(default_factory=dict)
    env: dict = _f(default_factory=dict)
    const: dict = _f(default_factory=dict)


def _key(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    raise VExprError("table key must be a string literal")


def _hilln(x, k, n):
    x = np.asarray(x, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 1.0 / (1.0 + (np.asarray(k, dtype=float) / np.where(x > 0, x, 1.0)) ** n)
    return np.where(x > 0, out, 0.0)


def _validate(node):
    """Reject anything outside the grammar at parse time."""
    if isinstance(node, ast.Expression):
        return _validate(node.body)
    if isinstance(node, ast.Constant):
        if not isinstance(node.value, (int, float)) or isinstance(node.value, bool):
            raise VExprError(f"bad constant {node.value!r}")
        return
    if isinstance(node, ast.Name):
        return
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            raise VExprError("operator not allowed")
        _validate(node.left); _validate(node.right); return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.USub, ast.UAdd)):
            raise VExprError("unary operator not allowed")
        _validate(node.operand); return
    if isinstance(node, ast.Compare):
        if len(node.ops) != 1:
            raise VExprError("chained comparisons not allowed")
        _validate(node.left); _validate(node.comparators[0]); return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCS or node.keywords:
            raise VExprError("function not allowed")
        lo, hi = _FUNCS[node.func.id]
        if len(node.args) < lo or (hi is not None and len(node.args) > hi):
            raise VExprError(f"{node.func.id}: wrong number of arguments")
        for a in node.args:
            _validate(a)
        return
    if isinstance(node, ast.Subscript):
        v = node.value
        if isinstance(v, ast.Name) and v.id in (_PER_CELL_TABLES | _SCALAR_TABLES):
            _key(node.slice); return
        if (isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name)
                and v.value.id == "neighbors" and v.attr in _NEIGHBOR_TABLES):
            _key(node.slice); return
        raise VExprError("subscript not allowed")
    raise VExprError(f"syntax not allowed: {type(node).__name__}")


_CMP = {ast.Lt: np.less, ast.LtE: np.less_equal, ast.Gt: np.greater,
        ast.GtE: np.greater_equal, ast.Eq: np.equal, ast.NotEq: np.not_equal}


def _ev(node, ctx: VContext):
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id == "size":
            return ctx.size
        if node.id == "c":
            return ctx.c
        if node.id in ctx.const:
            return float(ctx.const[node.id])
        raise VExprError(f"unknown name {node.id!r}")
    if isinstance(node, ast.BinOp):
        a, b = _ev(node.left, ctx), _ev(node.right, ctx)
        op = node.op
        if isinstance(op, ast.Add):
            return a + b
        if isinstance(op, ast.Sub):
            return a - b
        if isinstance(op, ast.Mult):
            return a * b
        if isinstance(op, ast.Div):
            with np.errstate(divide="ignore", invalid="ignore"):
                return np.divide(a, b)
        return np.power(np.asarray(a, dtype=float), b)
    if isinstance(node, ast.UnaryOp):
        v = _ev(node.operand, ctx)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.Compare):
        return _CMP[type(node.ops[0])](_ev(node.left, ctx), _ev(node.comparators[0], ctx)).astype(float)
    if isinstance(node, ast.Call):
        args = [_ev(a, ctx) for a in node.args]
        fn = node.func.id
        if fn == "exp":
            return np.exp(args[0])
        if fn == "hill":
            with np.errstate(divide="ignore", invalid="ignore"):
                return np.divide(args[0], args[1] + args[0])
        if fn == "hilln":
            return _hilln(*args)
        red = np.minimum if fn == "min" else np.maximum
        out = args[0]
        for a in args[1:]:
            out = red(out, a)
        return out
    if isinstance(node, ast.Subscript):
        k = _key(node.slice)
        v = node.value
        if isinstance(v, ast.Attribute):
            table = ctx.shared_surface if v.attr == "shared_surface" else ctx.count
            return table.get(k, 0.0)
        name = v.id
        if name == "const":
            if k not in ctx.const:
                raise VExprError(f"unknown const {k!r}")
            return float(ctx.const[k])
        table = {"field": ctx.field, "scalar": ctx.scalar, "ode": ctx.ode,
                 "env": ctx.env}[name]
        return table.get(k, 0.0)
    raise VExprError(f"cannot evaluate {type(node).__name__}")


class _Compiled:
    __slots__ = ("source", "tree")

    def __init__(self, source: str, tree):
        self.source, self.tree = source, tree

    def __call__(self, ctx: VContext):
        out = _ev(self.tree.body, ctx)
        if np.ndim(out) == 0:
            return np.full(ctx.n, float(out)) if ctx.n != 1 else np.array([float(out)])
        return np.asarray(out, dtype=float)

    def scalar(self, ctx: VContext) -> float:
        """Evaluate an expression that uses only scalar tables -> one float."""
        return float(np.asarray(_ev(self.tree.body, ctx), dtype=float).reshape(-1)[0])

    def __repr__(self):
        return f"vexpr({self.source!r})"


def compile_vexpr(source) -> _Compiled:
    """Parse + validate ``source`` once; the result is callable on a :class:`VContext`."""
    if isinstance(source, (int, float)):
        source = repr(float(source))
    if not isinstance(source, str) or not source.strip():
        raise VExprError("expression must be a non-empty string")
    if len(source) > 4000:
        raise VExprError("expression too long")
    source = " ".join(source.split())   # YAML folded blocks may keep newlines
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as e:
        raise VExprError(f"syntax error in {source!r}: {e}") from None
    _validate(tree)
    return _Compiled(source, tree)


def names_used(expr: _Compiled) -> dict:
    """{table: set(keys)} referenced by a compiled expression (for wiring checks)."""
    out: dict = {}
    for node in ast.walk(expr.tree):
        if isinstance(node, ast.Subscript):
            v = node.value
            tbl = v.attr if isinstance(v, ast.Attribute) else getattr(v, "id", None)
            try:
                out.setdefault(tbl, set()).add(_key(node.slice))
            except VExprError:
                pass
    return out
