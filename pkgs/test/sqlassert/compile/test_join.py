import pytest
from z3 import IntVal, Or, Sum, sat, unsat

from sqlassert.compile import build_verifier

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS t1(a INT PRIMARY KEY, b1 BOOL);\n"
    "CREATE TABLE IF NOT EXISTS t2(a INT PRIMARY KEY, b2 INT);\n"
)


@pytest.mark.skip(reason="not implemented yet")
def test_inner_join():
    solver, model = build_verifier(_SCHEMA, "select t1.a FROM t1 INNER JOIN t2;\n")
    assert solver.check() == sat

    t1, t2 = model.tables["t1"], model.tables["t2"]
    out = model.result
    D = model.domains["INT"].values

    count_t1 = Sum([t1.bag[t1.constructor(IntVal(x), IntVal(y))] for x in D for y in D])
    count_t2 = Sum([t2.bag[t2.constructor(IntVal(x), IntVal(y))] for x in D for y in D])
    count_out = Sum([out.bag[IntVal(s)] for s in out.domains[0]])

    solver.add(
        Or(
            count_out > count_t1,
            count_out > count_t2,
        )
    )
    assert solver.check() == unsat


@pytest.mark.skip(reason="not implemented yet")
def test_left_outer_join():
    solver, model = build_verifier(_SCHEMA, "select t1.a FROM t1 LEFT OUTER JOIN t2;\n")
    assert solver.check() == sat

    t1, _ = model.tables["t1"], model.tables["t2"]
    out = model.result
    D = model.domains["INT"].values

    count_t1 = Sum([t1.bag[t1.constructor(IntVal(x), IntVal(y))] for x in D for y in D])
    count_out = Sum([out.bag[IntVal(s)] for s in out.domains[0]])

    solver.add(count_out > count_t1)
    assert solver.check() == unsat
