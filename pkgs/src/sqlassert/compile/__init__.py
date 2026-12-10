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
        dialect: Dialect | str | None = None,
        multiplicity: int = 2,
        domain_specs: DomainSpecs | None = None,
    ) -> tuple[z3.Solver, QueryModel]

``domain_specs``
    The :class:`~sqlassert.compile.types.DomainSpecs` that bounds every column.
    It supports per-column overrides via ``column_overrides`` keyed by
    ``(table_name, column_name)``, falling back to the per-type ``for_types``
    table.

Return value
    ``(solver, model)`` where ``model`` is a
    :class:`~sqlassert.compile.types.QueryModel`. See that class for the exact
    meaning of the second element.
"""

from __future__ import annotations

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
    dialect: Dialect | str | None = None,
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
        domain_specs = DEFAULT_DOMAIN_SPECS

    model = QueryModel(
        dialect=dialect, multiplicity=multiplicity, domain_specs=domain_specs
    )
    verifier = Verifier(dialect, model)
    verifier.compile_schema(schema_sql)
    verifier.compile_candidate(candidate_sql)
    return verifier.solver, model
