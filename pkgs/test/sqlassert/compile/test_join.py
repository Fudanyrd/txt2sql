from z3 import BoolVal, IntVal, Or, Sum, sat, unsat

from sqlassert.compile import build_verifier

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS t1(a INT PRIMARY KEY, b1 BOOL);\n"
    "CREATE TABLE IF NOT EXISTS t2(a INT PRIMARY KEY, b2 INT);\n"
)


def _count_t1(model):
    t1 = model.tables["t1"]
    D = model.domains["INT"].values
    B = model.domains["BOOL"].values
    return Sum([t1.bag[t1.constructor(IntVal(x), BoolVal(y))] for x in D for y in B])


def _count_t2(model):
    t2 = model.tables["t2"]
    D = model.domains["INT"].values
    return Sum([t2.bag[t2.constructor(IntVal(x), IntVal(y))] for x in D for y in D])


def test_inner_join():
    solver, model = build_verifier(
        _SCHEMA, "select t1.a FROM t1 INNER JOIN t2 ON t1.a = t2.a;\n"
    )
    assert solver.check() == sat

    out = model.result
    count_t1 = _count_t1(model)
    count_t2 = _count_t2(model)
    count_out = Sum([out.bag[IntVal(s)] for s in out.domains[0]])

    solver.add(
        Or(
            count_out > count_t1,
            count_out > count_t2,
        )
    )
    assert solver.check() == unsat


def test_left_outer_join():
    solver, model = build_verifier(
        _SCHEMA, "select t1.a FROM t1 LEFT OUTER JOIN t2 ON t1.a = t2.a;\n"
    )
    assert solver.check() == sat

    out = model.result
    count_t1 = _count_t1(model)
    count_out = Sum([out.bag[IntVal(s)] for s in out.domains[0]])

    solver.add(Or(count_out < count_t1, count_out > count_t1))
    assert solver.check() == unsat


def test_right_outer_join():
    solver, model = build_verifier(
        _SCHEMA, "select t2.a FROM t1 RIGHT OUTER JOIN t2 ON t1.a = t2.a;\n"
    )
    assert solver.check() == sat

    out = model.result
    count_t2 = _count_t2(model)
    count_out = Sum([out.bag[IntVal(s)] for s in out.domains[0]])

    solver.add(Or(count_out < count_t2, count_out > count_t2))
    assert solver.check() == unsat


def test_full_outer_join():
    solver, model = build_verifier(
        _SCHEMA, "select 1 FROM t1 FULL OUTER JOIN t2 ON t1.a = t2.a;\n"
    )
    assert solver.check() == sat

    out = model.result
    count_t1 = _count_t1(model)
    count_t2 = _count_t2(model)
    count_out = Sum([out.bag[IntVal(s)] for s in out.domains[0]])

    solver.add(
        Or(
            count_out < count_t1,
            count_out < count_t2,
            count_out > count_t1 + count_t2,
        )
    )
    assert solver.check() == unsat


def test_cross_join():
    solver, model = build_verifier(_SCHEMA, "select t1.a FROM t1 CROSS JOIN t2;\n")
    assert solver.check() == sat

    out = model.result
    count_t1 = _count_t1(model)
    count_t2 = _count_t2(model)
    count_out = Sum([out.bag[IntVal(s)] for s in out.domains[0]])

    solver.add(Or(count_out < count_t1 * count_t2, count_out > count_t1 * count_t2))
    assert solver.check() == unsat
