"""Check that crucial python dependencies are met.

(Created at the starting point of the project to verify CI workflows)
"""


def test_z3_functional():
    from z3 import Int, Solver, sat, unsat

    x, y = Int("x"), Int("y")
    solver = Solver()
    solver.add(x > 10, y == x + 2)
    assert solver.check() == sat

    solver.push()
    solver.add(y < 11)
    assert solver.check() == unsat

    solver.pop()
    assert solver.check() == sat


def test_sqlglot_functional():
    import sqlglot

    res = sqlglot.transpile(
        "SELECT EPOCH_MS(1618088028295)", read="duckdb", write="hive"
    )[0]
    assert "FROM_UNIXTIME" in res


if __name__ == "__main__":
    test_z3_functional()
    test_sqlglot_functional()
