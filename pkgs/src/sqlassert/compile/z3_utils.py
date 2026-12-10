"""Dialect-neutral Z3 Utilities.

DO NOT import ``sqlassert.compile.verfiers`` from this module; also do not
import ``sqlglot`` because its building blocks mahy be bound to a specific
SQL dialect.
"""

import re
from collections.abc import Callable
from typing import Any

import z3

from sqlassert.compile import UnsupportedSQL
from sqlassert.compile.types import Column


def z3_to_python_value(term: z3.ExprRef) -> Any:
    """Reduce a ground term to a Python value (int, float, or bool)."""
    term = z3.simplify(term)
    if z3.is_int_value(term):
        return term.as_long()
    if z3.is_rational_value(term):
        return float(term.as_fraction())
    if z3.is_algebraic_value(term):
        return float(term.approx(16).as_fraction())
    if z3.is_true(term):
        return True
    if z3.is_false(term):
        return False
    raise UnsupportedSQL(f"cannot ground term: {term}")


# maps type names to functions that produce a z3 sort for that type.
Z3_TYPE_SORTS: dict[str, Callable[..., z3.SortRef]] = {
    "BOOL": lambda *_: z3.BoolSort(),
    "INT": lambda *_: z3.IntSort(),
    "REAL": lambda *_: z3.RealSort(),
}

Z3_EXPR_REFS: dict[str, Callable[..., z3.ExprRef]] = {
    "BOOL": lambda value: z3.BoolVal(bool(value)),
    "INT": lambda value: z3.IntVal(int(value)),
    "REAL": lambda value: z3.RealVal(value),
}

# ---------------------------------------------------------------------------
# Tuple sorts
# ---------------------------------------------------------------------------

_IDENT = re.compile(r"\W")


def z3_name(name: str) -> str:
    name = _IDENT.sub("_", name)
    if not name or name[0].isdigit():
        name = "q_" + name
    return name


def make_tuple_sort(
    name: str, columns: list[Column]
) -> tuple[z3.SortRef, Callable, dict]:
    if len(columns) == 1:
        col = columns[0]
        return col.sort, (lambda *a: a[0]), {col.name: (lambda t: t)}

    dt = z3.Datatype(z3_name(name))
    dt.declare("mk", *[(f"f{i}", col.sort) for i, col in enumerate(columns)])
    sort = dt.create()
    constructor = sort.mk
    accessors = {col.name: getattr(sort, f"f{i}") for i, col in enumerate(columns)}
    return sort, constructor, accessors
