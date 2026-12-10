"""Data model describing the result of :func:`sqlassert.compile.build_verifier`.

The verifier treats every SQL relation as a *bag of tuples*. A bag is encoded
as an SMT array

    tuple_sort -> IntSort

that maps a tuple to the number of copies (multiplicity) of that tuple in the
relation. Multiplicities are non-negative and bounded by a global constant
``M`` (see :class:`QueryModel.multiplicity`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import z3


class Dialect(str, Enum):
    """SQL dialects accepted by ``build_verifier(dialect=...)``.

    Values are passed straight through to ``sqlglot``'s ``read``/``write``
    parameters, so any sqlglot-supported dialect may be added here.
    """

    SQLITE = "sqlite"
    POSTGRES = "postgres"
    MYSQL = "mysql"
    DUCKDB = "duckdb"
    BIGQUERY = "bigquery"


@dataclass(frozen=True)
class Domain:
    """A finite, ordered set of ground values that bounds one SQL type.

    Attributes
    ----------
    type_name:
        Normalized (uppercased) SQL type name, e.g. ``"INT"`` or ``"REAL"``.
        This is the key under which the domain is stored in
        :class:`QueryModel.domains`.
    values:
        The bounded universe for the type. Every attribute of this type may
        only take one of these values.
    """

    type_name: str
    values: tuple[Any, ...]


@dataclass(frozen=True)
class Column:
    """One column of a :class:`Relation`."""

    name: str
    type_name: str
    sort: z3.SortRef


@dataclass(frozen=True)
class DomainSpecs:
    """Specifications of a bounded domain for a SQL.

    It first matches the ``column_overrides`` table (keyed by table name and
    column name) and then the ``for_types`` table (keyed by type name).
    ``for_types`` is required to cover all possible type names, so this
    searching will always succeed.
    """

    for_types: dict[str, Domain]
    column_overrides: dict[tuple[str, str], Domain] = field(default_factory=dict)

    def get_domain(self, table_name: str, column_name: str, type_name: str) -> Domain:
        """Return the bounded domain for a column of a table.

        The search order is:

        1. ``column_overrides[(table_name, column_name)]``
        2. ``for_types[type_name]``

        Parameters
        ----------
        table_name:
            Name of the table containing the column.
        column_name:
            Name of the column.
        type_name:
            Normalized (uppercased) SQL type name of the column.
        """
        t, c = table_name.lower(), column_name.lower()
        if (t, c) in self.column_overrides:
            return self.column_overrides[(t, c)]
        return self.for_types[type_name.upper()]


DEFAULT_DOMAIN_SPECS = DomainSpecs(
    for_types={
        "INT": Domain("INT", (0, 1, 2)),
        "REAL": Domain("REAL", (0.0, 1.0, 2.0)),
        "BOOL": Domain("BOOL", (False, True)),
    },
    column_overrides={},
)


@dataclass
class Relation:
    """A bag of tuples, fully encoded for the bounded type domains.

    Attributes
    ----------
    name:
        Lower-cased name used as the z3 symbol / key in :class:`QueryModel`.
    columns:
        Output columns in order.
    tuple_sort:
        Sort of a single tuple. A datatype sort for arity >= 2; the single
        column's value sort for arity == 1.
    constructor:
        Builds a tuple term from one term per column. For arity == 1 this is
        the identity function.
    accessors:
        Maps a column name to ``tuple_term -> column_term``.
    bag:
        The multiplicity array ``tuple_sort -> IntSort``.
    domains:
        Per-column bounded value lists (``domains[i]`` bounds ``columns[i]``).
    key_columns:
        Column names forming the primary key (empty if the relation has none).
    """

    name: str
    columns: list[Column]
    tuple_sort: z3.SortRef
    constructor: Callable[..., z3.ExprRef]
    accessors: dict[str, Callable[[z3.ExprRef], z3.ExprRef]]
    bag: z3.ArrayRef
    domains: list[tuple[Any, ...]]
    key_columns: list[str] = field(default_factory=list)

    @property
    def arity(self) -> int:
        return len(self.columns)


@dataclass
class QueryModel:
    """Second return value of :func:`build_verifier`.

    This is the compiled model that the caller uses to state and check
    correctness criteria. It exposes:

    * ``tables`` -- base relations parsed from ``schema_sql``.
    * ``aliases`` -- named intermediate relations from ``WITH ... AS`` (and
      nested named subqueries).
    * ``result`` -- the relation produced by the top-level ``candidate_sql``.
    * ``relations`` -- convenience view merging all of the above.
    * ``domain_specs`` -- the :class:`DomainSpecs` used to bound every column,
      whose ``for_types`` table is guaranteed to contain at least ``"INT"``
      and ``"REAL"`` (see also the ``domains`` convenience property).

    Important invariant: a relation's ``bag`` is *only* defined on the bounded
    domain stored in ``Relation.domains`` (the Cartesian product of the
    per-column value lists). The solver leaves values outside that domain
    unconstrained, so callers must restrict any correctness criterion to the
    bounded domain -- exactly as done in the ``eg.py`` reference encoding.
    """

    dialect: str
    multiplicity: int
    domain_specs: DomainSpecs
    tables: dict[str, Relation] = field(default_factory=dict)
    aliases: dict[str, Relation] = field(default_factory=dict)
    result: Relation | None = None

    @property
    def domains(self) -> dict[str, Domain]:
        """Per-type bounded universes (``domain_specs.for_types``).

        Kept for convenience; per-column overrides are only visible through
        :attr:`domain_specs`.
        """
        return self.domain_specs.for_types

    @property
    def relations(self) -> dict[str, Relation]:
        out: dict[str, Relation] = dict(self.tables)
        out.update(self.aliases)
        if self.result is not None:
            out[self.result.name] = self.result
        return out
