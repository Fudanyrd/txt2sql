import os
from pathlib import Path

from sqlassert.dataset.birdsql.mini_interact import MiniInteractLoader


def test_valid_schema(tmp_path):
    db_path = Path(tmp_path) / "db"
    os.mkdir(db_path)
    schema_path = db_path / "db_schema.txt"
    # a schema mirroring the hulushows database.
    schema_sql = (
        "CREATE TABLE IF NOT EXISTS tbl(a INT, b INT);\n"
        "/*\n"
        "3 example rows:\n"
        "0 1\n"
        "2 3\n"
        "4 5\n"
        "*/\n"
    )
    with open(schema_path, "w") as fobj:
        fobj.write(schema_sql)

    assert MiniInteractLoader(directory=db_path).load_schema() == schema_sql


def test_schema_containing_example_rows(tmp_path):
    db_path = Path(tmp_path) / "db"
    os.mkdir(db_path)
    schema_path = db_path / "db_schema.txt"
    schema_sql = (
        "CREATE TABLE IF NOT EXISTS tbl(a INT, b INT);\n"
        "First 3 rows:\n"
        "0 1\n"
        "2 3\n"
        "4 5\n"
        "...\n"
    )
    with open(schema_path, "w") as fobj:
        fobj.write(schema_sql)

    sanitized_sql = (
        "CREATE TABLE IF NOT EXISTS tbl(a INT, b INT);\n"
        "-- First 3 rows:\n"
        "-- 0 1\n"
        "-- 2 3\n"
        "-- 4 5\n"
        "-- ...\n"
    )
    assert MiniInteractLoader(directory=db_path).load_schema() == sanitized_sql
