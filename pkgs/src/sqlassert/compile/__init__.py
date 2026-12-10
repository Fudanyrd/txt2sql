"""SMT encoder for SQL schema + candidate query.

This module implements :func:`build_verifier`, the entry point that compiles a
database schema and a candidate SQL query into a z3 solver whose constraints
capture *only* the semantics derived from the schema (type bounds, primary
keys, foreign keys, uniqueness) and the candidate query (relational bag
semantics). No user-defined correctness criteria are added here.

## Contract of ``build_verifier``

    def build_verifier(
        schema_sql: str,
        candidate_sql: str,
        *args: Domain,
        dialect: Dialect | str | None = None,
        int_domain: Sequence[int] | None = None,
        real_domain: Sequence[float] | None = None,
        multiplicity: int = 2,
        domain_specs: DomainSpecs | None = None,
    ) -> tuple[z3.Solver, QueryModel]

``domain_specs``
    The :class:`~sqlassert.compile.types.DomainSpecs` that bounds every column.
    It supports per-column overrides via ``column_overrides`` keyed by
    ``(table_name, column_name)``, falling back to the per-type ``for_types``
    table. When given, it takes precedence over ``*args``, ``int_domain`` and
    ``real_domain``; otherwise those legacy arguments are used to construct a
    ``DomainSpecs``.

``*args``
    Zero or more :class:`~sqlassert.compile.types.Domain` objects. They add a
    bounded universe for a (possibly user-defined) type or override the builtin
    ``INT``/``REAL`` domains. When a ``Domain`` targets ``INT`` or ``REAL`` it
    takes precedence over the ``int_domain``/``real_domain`` keyword arguments.

Return value
    ``(solver, model)`` where ``model`` is a
    :class:`~sqlassert.compile.types.QueryModel`. See that class for the exact
    meaning of the second element.
"""

from __future__ import annotations

from collections.abc import Sequence

import z3

from sqlassert.compile.types import (
    DEFAULT_DOMAIN_SPECS,
    Dialect,
    Domain,
    DomainSpecs,
    QueryModel,
    Relation,
)

__all__ = [
    "Column",
    "Dialect",
    "Domain",
    "DomainSpecs",
    "QueryModel",
    "Relation",
    "UnsupportedSQL",
    "build_verifier",
]


class UnsupportedSQL(Exception):
    """Raised when a schema/query feature is not (yet) encodable."""


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def build_verifier(
    schema_sql: str,
    candidate_sql: str,
    *args: Domain,
    dialect: Dialect | str | None = None,
    int_domain: Sequence[int] | None = None,
    real_domain: Sequence[float] | None = None,
    multiplicity: int = 2,
    domain_specs: DomainSpecs | None = None,
) -> tuple[z3.Solver, QueryModel]:
    """Compile ``schema_sql`` + ``candidate_sql`` into a z3 solver.

    See the module docstring for the full contract.
    """
    from sqlassert.compile.verifiers.base import Verifier

    if dialect is None:
        dialect = "sqlite"
    dialect = Dialect(dialect).value if isinstance(dialect, Dialect) else str(dialect)

    if domain_specs is None:
        for_types: dict[str, Domain] = dict(DEFAULT_DOMAIN_SPECS.for_types)
        if int_domain is not None:
            for_types["INT"] = Domain("INT", tuple(int_domain))
        if real_domain is not None:
            for_types["REAL"] = Domain("REAL", tuple(real_domain))
        for extra in args:
            for_types[extra.type_name.upper()] = extra
        domain_specs = DomainSpecs(for_types=for_types)

    model = QueryModel(
        dialect=dialect, multiplicity=multiplicity, domain_specs=domain_specs
    )
    verifier = Verifier(dialect, model)
    verifier.compile_schema(schema_sql)
    verifier.compile_candidate(candidate_sql)
    return verifier.solver, model
