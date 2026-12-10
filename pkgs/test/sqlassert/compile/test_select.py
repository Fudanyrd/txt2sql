"""Tests for the SQL verifier contract (:func:`sqlassert.compile.build_verifier`)."""

from z3 import And, IntVal, Or, Solver, Sum, sat, unsat

from sqlassert.compile import build_verifier
from sqlassert.compile.types import (
    DEFAULT_DOMAIN_SPECS,
    Domain,
    DomainSpecs,
    QueryModel,
    Relation,
)


def test_return_value_contract_int_and_real():
    """build_verifier returns (Solver, QueryModel) with INT/REAL domains."""
    solver, model = build_verifier(
        "CREATE TABLE tbl (a INT, b REAL);",
        "SELECT a + b FROM tbl;",
    )
    assert isinstance(solver, Solver)
    assert isinstance(model, QueryModel)
    assert isinstance(model.tables["tbl"], Relation)
    assert model.domains["INT"].values == (0, 1, 2)
    assert model.domains["REAL"].values == (0.0, 1.0, 2.0)
    assert model.result is not None
    assert model.tables["tbl"].columns[0].type_name == "INT"
    assert model.tables["tbl"].columns[1].type_name == "REAL"
    assert solver.check() == sat


def test_custom_domains_via_args():
    """Domain objects in *args override / extend the builtin domains."""
    _, model = build_verifier(
        "CREATE TABLE t (a INT, b REAL);",
        "SELECT a FROM t;",
        domain_specs=DomainSpecs(
            for_types={
                **DEFAULT_DOMAIN_SPECS.for_types,
                "INT": Domain("INT", (0, 5, 9)),
            },
            column_overrides={},
        ),
    )
    # explicit Domain in *args takes precedence over the keyword shortcut.
    assert model.domains["INT"].values == (0, 5, 9)


def test_per_column_domain_overrides():
    """DomainSpecs.column_overrides bounds one column independently of its type."""
    specs = DomainSpecs(
        for_types={
            "INT": Domain("INT", (0, 1, 2)),
            "REAL": Domain("REAL", (0.0, 1.0, 2.0)),
            "BOOL": Domain("BOOL", (False, True)),
        },
        column_overrides={("t", "a"): Domain("INT", (10, 20, 30))},
    )
    solver, model = build_verifier(
        "CREATE TABLE t (a INT, b INT);",
        "SELECT a FROM t;",
        domain_specs=specs,
    )
    assert model.tables["t"].domains[0] == (10, 20, 30)
    assert model.tables["t"].domains[1] == (0, 1, 2)
    assert model.result.domains == [[10, 20, 30]]
    assert solver.check() == sat


def test_size_preservation_matches_reference_example():
    """SELECT a+b FROM tbl preserves the table size (eg.py scenario)."""
    solver, model = build_verifier(
        "CREATE TABLE tbl (a INT, b INT);",
        "SELECT a + b FROM tbl;",
    )
    tbl = model.tables["tbl"]
    out = model.result
    D = model.domains["INT"].values
    count_tbl = Sum(
        [tbl.bag[tbl.constructor(IntVal(x), IntVal(y))] for x in D for y in D]
    )
    count_out = Sum([out.bag[IntVal(s)] for s in out.domains[0]])
    solver.add(count_out != count_tbl)
    assert solver.check() == unsat


def test_primary_key_encoded():
    """A primary key forbids two rows sharing the same key value."""
    solver, model = build_verifier(
        "CREATE TABLE t (a INT PRIMARY KEY, b INT);",
        "SELECT a FROM t;",
    )
    t = model.tables["t"]
    assert t.key_columns == ["a"]
    D = model.domains["INT"].values
    assert solver.check() == sat
    solver.add(Sum([t.bag[t.constructor(IntVal(0), IntVal(y))] for y in D]) > 1)
    assert solver.check() == unsat


def test_foreign_key_encoded():
    """A foreign key value present in the child must exist in the parent."""
    solver, model = build_verifier(
        "CREATE TABLE u (x INT PRIMARY KEY);"
        "CREATE TABLE t (a INT, FOREIGN KEY (a) REFERENCES u(x));",
        "SELECT a FROM t;",
    )
    assert solver.check() == sat
    t = model.tables["t"]
    u = model.tables["u"]
    D = model.domains["INT"].values
    solver.add(
        Or(
            *[
                And(
                    t.bag[t.constructor(IntVal(v))] > 0,
                    u.bag[u.constructor(IntVal(v))] == 0,
                )
                for v in D
            ]
        )
    )
    assert solver.check() == unsat


def test_cte_is_a_named_relation():
    """WITH ... AS produces a named intermediate relation in model.aliases."""
    _, model = build_verifier(
        "CREATE TABLE tbl (a INT, b INT);",
        "WITH cte AS (SELECT a + b AS s FROM tbl) SELECT s * 2 FROM cte;",
    )
    assert "cte" in model.aliases
    assert model.aliases["cte"].columns[0].name == "s"
    assert "cte" in model.relations


def test_dialect_selection():
    """Postgres REAL is parsed (normalized to FLOAT) and encoded as REAL."""
    _, model = build_verifier(
        "CREATE TABLE t (x REAL);",
        "SELECT x FROM t;",
        dialect="postgres",
    )
    assert model.tables["t"].columns[0].type_name == "REAL"


def test_where_clause_filters():
    """A WHERE predicate is evaluated over the bounded domain."""
    solver, model = build_verifier(
        "CREATE TABLE t (a INT, b INT);",
        "SELECT a FROM t WHERE b > 1;",
    )
    assert model.result.domains == [[0, 1, 2]]
    assert solver.check() == sat


def test_where_clause_applied():
    solver, model = build_verifier(
        "CREATE TABLE t (a INT, b INT);",
        "SELECT b FROM t WHERE b > 1;",
    )
    assert model.result.domains == [[2]]
    assert solver.check() == sat

    out = model.result
    count_out_le_1 = Sum([out.bag[IntVal(s)] for s in out.domains[0] if s <= 1])
    solver.add(count_out_le_1 > 0)
    assert solver.check() == unsat
