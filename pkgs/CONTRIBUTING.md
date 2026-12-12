# Contributing to `sqlassert`

`sqlassert` is the SMT encoder for SQL operators: it compiles a database schema
plus a candidate query into a `z3` solver that captures schema-derived
constraints (type bounds, primary/foreign keys, uniqueness) and relational bag
semantics.

## Development environment

We use [uv](https://docs.astral.sh/uv/) as the package manager (not `pip`).
Python 3.10 is the minimum supported version (see `.python-version`).

```bash
# Install the project and its dev dependencies (locked):
uv sync --dev --locked
```

All commands below run through `uv run`, which uses the project's virtualenv.

## Build, lint, and test

```bash
# Build the distribution (uses the uv_build backend):
uv build

# Check formatting (CI runs this):
uv run ruff format --check src/ test/

# Apply formatting:
uv run ruff format src/ test/

# Lint:
uv run ruff check src/ test/

# Test:
uv run pytest test/
```

These are exactly the commands run by `.github/workflows/python.yml`, so CI
should stay green locally. A good pre-commit habit is:

```bash
uv run ruff format src/ test/ && uv run ruff check src/ test/ && uv run pytest test/
```

## Not-implemented features in `Verifier`

`sqlassert.compile.verifiers.base.Verifier` is deliberately minimal. Anything
outside the implemented surface raises `UnsupportedSQL` (or is silently
ignored, as noted). The following features are **not implemented yet**:

### Data types

Only `INT`, `REAL`, and `BOOL` are encodable. `Verifier._normalize_type`
collapses many SQL type names into those three, but everything else is
unsupported:

- String types (`TEXT`, `VARCHAR`, `CHAR`, ...). String literals explicitly
  raise `UnsupportedSQL` in `_literal_value`.
- ~~Date/time types (`DATE`, `TIMESTAMP`, `TIME`, `DATETIME`)~~.
- ~~Binary/`BLOB`, `JSON`, and other non-numeric types~~.
- ~~Exact-scaled decimals collapse to `REAL`; their exactness is not preserved~~.

### Query constructs

- `JOIN` (inner / outer / cross) and `FROM`-less `SELECT` — both raise in
  `_compile_select`.
- `GROUP BY` / `HAVING`.
- `ORDER BY`.
- `DISTINCT`.
- Aggregate functions (`SUM`, `COUNT`, `AVG`, `MIN`, `MAX`).
- Set operations (`UNION`, `INTERSECT`, `EXCEPT`).
- `LIMIT` / `OFFSET`.
- ~~Subqueries in `FROM` and scalar subqueries (`_resolve_relation` only looks up base tables and CTE aliases)~~.
- ~~window functions~~


### Expression operators

- `LIKE` / `ILIKE`, `IN`, `BETWEEN`.
- `CASE WHEN ... THEN ...`.
- `CAST` / `CONVERT`.
- String functions, and math functions other than `ABS` / `+ - * / ^`.

### Semantic notes / partial behavior

- **Division** is dialect-inaccurate: `_compile_div` uses SMT division for all
  dialects, but SQLite `/` is real division while Postgres `/` truncates for
  integers. See the `NOTE` in `_compile_div`.
- `CREATE VIEW` and `CREATE INDEX` are parsed but intentionally ignored (an
  index imposes no logical constraint; views are not compiled).
- `WHERE`/`HAVING` predicates must *ground to a literal* over the bounded
  domain; a predicate that stays symbolic raises `UnsupportedSQL`.
- `SQLiteVerifier` (a subclass that adds the `LONG` type) is defined but not yet
  wired into `build_verifier`, which always instantiates the base `Verifier`.

## Adding new SQL data types

A new type must be registered in three places, all keyed by the **normalized
(uppercased) type name** (e.g. `"DATE"`):

1. `src/sqlassert/compile/z3_utils.py` (dialect-neutral; do **not** import
   `sqlglot` here):
   - `Z3_TYPE_SORTS`: add a sort constructor, e.g.
     `"DATE": lambda *_: z3.IntSort()`.
   - `Z3_EXPR_REFS`: add a value constructor, e.g.
     `"DATE": lambda value: z3.IntVal(int(value))`.

2. `src/sqlassert/compile/verifiers/base.py` (sqlglot-aware):
   - Add the concrete SQL type names to the matching `ClassVar` set
     (`_INT_TYPES`, `_REAL_TYPES`, `_BOOLEAN_TYPES`), or add a new set and a
     branch in `_normalize_type` that returns your normalized name.
   - If the type can appear as a literal, handle it in `_literal_value`.
   - If a column of that sort should map back to the type name, extend
     `_compile_column`.

3. `src/sqlassert/compile/types.py`:
   - Add a `Domain` for the type to `DEFAULT_DOMAIN_SPECS.for_types`. This is
     required: `DomainSpecs.get_domain` assumes `for_types` covers every type
     name, and `_compile_create_table` calls it unconditionally.

4. Add a test in `test/sqlassert/compile/types/` (see below).

If the type is dialect-specific (like `LONG` in SQLite), add it to the
appropriate subclass in `src/sqlassert/compile/verifiers/` instead of (or in
addition to) the base class, following `SQLiteVerifier`.

## Adding new SQL operators

Operators are dispatched by sqlglot node class via `Verifier._EXPR_COMPILERS`:

1. In `src/sqlassert/compile/verifiers/base.py`, add an entry mapping the
   `sqlglot.exp.*` node class to a lambda of the form
   `lambda self, node, env: self._compile_*(node, env)`.
2. Reuse an existing helper when possible:
   - unary arithmetic/`ABS` -> `_compile_unary`
   - binary arithmetic -> `_compile_binary_arith`
   - comparisons -> `_compile_compare`
   - `AND`/`OR` -> `_compile_logical`
   - otherwise add a new `_compile_*` method that returns
     `(z3_term, type_name)`.
3. Add a test in `test/sqlassert/compile/operators/` (see below).

## Test directory structure

Tests mirror `src/sqlassert/...` and live under `test/sqlassert/...`. Within
`test/sqlassert/compile/`, use this layout:

```text
test/sqlassert/compile/
├── test_select.py        # end-to-end SELECT compilation (contract + bag semantics)
├── test_join.py          # JOIN compilation
├── types/                # one test module per SQL data type
│   ├── test_int.py
│   ├── test_real.py
│   └── test_bool.py
└── operators/            # one test module per operator family
    ├── test_arith.py     # + - * / ^ unary-minus ABS
    ├── test_compare.py   # = <> < <= > >=
    └── test_logical.py   # AND OR NOT
```

Rules:

- **New data type** -> create `test/sqlassert/compile/types/test_<type>.py`.
- **New operator** -> create `test/sqlassert/compile/operators/test_<family>.py`
  (group related operators, e.g. `test_like.py`, `test_in.py`, `test_case.py`).
- The top-level `test_select.py` / `test_join.py` remain the place for
  query-level (multi-clause) and relational-semantics tests; keep pure
  type/operator cases in their own modules.
- Name every file `test_*.py` and every function `test_*` so `pytest` collects
  them automatically.
