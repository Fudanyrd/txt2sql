import itertools
import operator
from collections import defaultdict
from collections.abc import Callable
from typing import Any, ClassVar

import sqlglot
import z3
from sqlglot import exp
from z3 import Solver

from sqlassert.compile import UnsupportedSQL
from sqlassert.compile.types import (
    Column,
    QueryModel,
    Relation,
)
from sqlassert.compile.z3_utils import (
    Z3_EXPR_REFS,
    Z3_TYPE_SORTS,
    make_tuple_sort,
    z3_to_python_value,
)


def _sort_for_type(type_name: str) -> z3.SortRef:
    constructor = Z3_TYPE_SORTS.get(type_name)
    if constructor is None:
        raise UnsupportedSQL(f"no SMT sort for type {type_name!r}")
    return constructor()


def _to_z3(value: Any, type_name: str) -> z3.ExprRef:
    constructor = Z3_EXPR_REFS.get(type_name)
    if constructor is None:
        raise UnsupportedSQL(f"no SMT constructor for type {type_name!r}")
    return constructor(value)


# ---------------------------------------------------------------------------
# Expression compiler
# ---------------------------------------------------------------------------


def _literal_value(node: exp.Literal) -> tuple[z3.ExprRef, str]:
    text = str(node.this)
    if node.args.get("is_string"):
        raise UnsupportedSQL("string literals are not supported yet")
    if any(c in text for c in ".eE"):
        return z3.RealVal(text), "REAL"
    return z3.IntVal(text), "INT"


# mirror ``sqlglot.generator.Generator``'s design to support
# multiple SQL dialects.
class Verifier:
    _INT_TYPES: ClassVar[set[str]] = {
        "INT",
        "INTEGER",
        "BIGINT",
        "SMALLINT",
        "TINYINT",
        "MEDIUMINT",
        "INT128",
        "INT256",
        "UINT",
        "UBIGINT",
        "USMALLINT",
        "UTINYINT",
        "UMEDIUMINT",
        "UINT128",
        "UINT256",
        "SERIAL",
        "BIGSERIAL",
        "SMALLSERIAL",
        "YEAR",
        "BIT",
    }
    _REAL_TYPES: ClassVar[set[str]] = {
        "FLOAT",
        "DOUBLE",
        "REAL",
        "DECIMAL",
        "DECIMAL32",
        "DECIMAL64",
        "DECIMAL128",
        "DECIMAL256",
        "BIGDECIMAL",
        "BIGNUM",
        "NUMERIC",
        "MONEY",
        "SMALLMONEY",
        "UDECIMAL",
    }
    _BOOLEAN_TYPES: ClassVar[set[str]] = {
        "BOOL",
        "BOOLEAN",
    }

    _EXPR_COMPILERS: ClassVar[dict[type[exp.Expression], Callable]] = {
        exp.Column: lambda self, node, env: self._compile_column(node, env),
        exp.Literal: lambda self, node, env: _literal_value(node),
        exp.Paren: lambda self, node, env: self._compile_expr(node.this, env),
        exp.Alias: lambda self, node, env: self._compile_expr(node.this, env),
        exp.Neg: lambda self, node, env: self._compile_unary(node, env, operator.neg),
        exp.Abs: lambda self, node, env: self._compile_unary(node, env, z3.Abs),
        exp.Add: lambda self, node, env: self._compile_binary_arith(
            node, env, operator.add
        ),
        exp.Sub: lambda self, node, env: self._compile_binary_arith(
            node, env, operator.sub
        ),
        exp.Mul: lambda self, node, env: self._compile_binary_arith(
            node, env, operator.mul
        ),
        exp.Div: lambda self, node, env: self._compile_div(node, env),
        exp.Pow: lambda self, node, env: self._compile_binary_arith(
            node, env, operator.pow
        ),
        exp.Boolean: lambda self, node, env: self._compile_boolean(node, env),
        exp.EQ: lambda self, node, env: self._compile_compare(node, env, operator.eq),
        exp.NEQ: lambda self, node, env: self._compile_compare(node, env, operator.ne),
        exp.GT: lambda self, node, env: self._compile_compare(node, env, operator.gt),
        exp.GTE: lambda self, node, env: self._compile_compare(node, env, operator.ge),
        exp.LT: lambda self, node, env: self._compile_compare(node, env, operator.lt),
        exp.LTE: lambda self, node, env: self._compile_compare(node, env, operator.le),
        exp.And: lambda self, node, env: self._compile_logical(node, env, z3.And),
        exp.Or: lambda self, node, env: self._compile_logical(node, env, z3.Or),
        exp.Not: lambda self, node, env: self._compile_not(node, env),
    }

    def _compile_expr(
        self, node: exp.Expression, env: dict[str, z3.ExprRef]
    ) -> tuple[z3.ExprRef, str]:
        """Compile a scalar SQL expression to ``(z3_term, type_name)``.

        ``env`` maps a column name to its symbolic variable. Only the numeric and
        boolean operators needed by common projection/WHERE clauses are handled;
        every other operator raises :class:`UnsupportedSQL`.
        """
        handler = self._EXPR_COMPILERS.get(type(node))
        if handler is None:
            raise UnsupportedSQL(f"unsupported expression: {node.sql()}")
        return handler(self, node, env)

    @staticmethod
    def _compile_column(
        node: exp.Column, env: dict[str, z3.ExprRef]
    ) -> tuple[z3.ExprRef, str]:
        name = node.name.lower()
        table = (node.table or "").lower()
        if table:
            key = (table, name)
            if key not in env:
                raise UnsupportedSQL(f"unknown column: {table}.{name}")
            term = env[key]
        else:
            if name not in env:
                raise UnsupportedSQL(f"unknown column: {name}")
            term = env[name]
        sort = term.sort()
        if sort == z3.IntSort():
            return term, "INT"
        if sort == z3.RealSort():
            return term, "REAL"
        if sort == z3.BoolSort():
            return term, "BOOL"
        raise UnsupportedSQL(f"unsupported column sort: {sort}")

    @staticmethod
    def _compile_boolean(
        node: exp.Boolean, env: dict[str, z3.ExprRef]
    ) -> tuple[z3.ExprRef, str]:
        return z3.BoolVal(bool(node.this)), "BOOL"

    def _compile_unary(
        self, node: exp.Expression, env: dict[str, z3.ExprRef], op: Callable
    ) -> tuple[z3.ExprRef, str]:
        term, t = self._compile_expr(node.this, env)
        return op(term), t

    def _compile_binary_arith(
        self, node: exp.Expression, env: dict[str, z3.ExprRef], op: Callable
    ) -> tuple[z3.ExprRef, str]:
        l, lt = self._compile_expr(node.this, env)
        r, rt = self._compile_expr(node.expression, env)
        return op(l, r), ("REAL" if "REAL" in (lt, rt) else "INT")

    def _compile_div(
        self, node: exp.Div, env: dict[str, z3.ExprRef]
    ) -> tuple[z3.ExprRef, str]:
        # NOTE: SQLite ``/`` is real division; Postgres ``/`` truncates for
        # integers. Dialect-accurate division is a TODO; we use SMT division.
        l, lt = self._compile_expr(node.this, env)
        r, rt = self._compile_expr(node.expression, env)
        if lt == rt == "INT":
            return z3.Div(l, r), "INT"
        return (l / r), "REAL"

    def _compile_compare(
        self, node: exp.Expression, env: dict[str, z3.ExprRef], op: Callable
    ) -> tuple[z3.ExprRef, str]:
        l, _ = self._compile_expr(node.this, env)
        r, _ = self._compile_expr(node.expression, env)
        return op(l, r), "BOOL"

    def _compile_logical(
        self, node: exp.Expression, env: dict[str, z3.ExprRef], op: Callable
    ) -> tuple[z3.ExprRef, str]:
        l, _ = self._compile_expr(node.this, env)
        r, _ = self._compile_expr(node.expression, env)
        return op(l, r), "BOOL"

    def _compile_not(
        self, node: exp.Not, env: dict[str, z3.ExprRef]
    ) -> tuple[z3.ExprRef, str]:
        term, _ = self._compile_expr(node.this, env)
        return z3.Not(term), "BOOL"

    def _normalize_type(self, dtype: exp.DataType.Type | str | None) -> str:
        name = getattr(dtype, "name", str(dtype or "")).upper()
        if name in self._INT_TYPES:
            return "INT"
        if name in self._REAL_TYPES:
            return "REAL"
        if name in self._BOOLEAN_TYPES:
            return "BOOL"
        raise UnsupportedSQL(f"unsupported SQL type: {name!r}")

    def __init__(self, dialect: str, model: QueryModel):
        self.dialect = dialect
        self.model = model
        self.solver = Solver()
        self._enum_cache: dict[str, list[tuple[tuple, z3.ExprRef]]] = {}

    # -- helpers ------------------------------------------------------------
    def _domain(self, table_name: str, column_name: str, type_name: str) -> tuple:
        dom = self.model.domain_specs.get_domain(table_name, column_name, type_name)
        return dom.values

    def _enumerate(self, rel: Relation) -> list[tuple[tuple, z3.ExprRef]]:
        """All concrete tuples of ``rel`` within its bounded domain."""
        if rel.name in self._enum_cache:
            return self._enum_cache[rel.name]
        per_col = [list(rel.domains[i]) for i in range(rel.arity)]
        rows = []
        for vals in itertools.product(*per_col):
            terms = [
                z3_to_python_value(_to_z3(v, col.type_name))
                for v, col in zip(vals, rel.columns)
            ]
            rows.append((tuple(vals), rel.constructor(*terms)))
        self._enum_cache[rel.name] = rows
        return rows

    # -- schema compilation --------------------------------------------------
    def compile_schema(self, schema_sql: str) -> None:
        statements = sqlglot.parse(schema_sql, read=self.dialect)
        self._compile_schema(statements)

    def _compile_schema(self, statements: list[exp.Expr]) -> None:
        for stmt in statements:
            if not isinstance(stmt, exp.Create):
                continue
            if stmt.kind == "TABLE":
                self._compile_create_table(stmt)
            elif stmt.kind == "INDEX":
                self._compile_create_index(stmt)
            # VIEWs and other statements are ignored for now.

    def _compile_create_table(self, create: exp.Create) -> None:
        schema = create.this
        table_name = schema.this.name.lower()
        columns: list[Column] = []
        key_columns: list[str] = []
        fks: list[tuple[list[str], str, list[str]]] = []

        for elem in schema.expressions:
            if isinstance(elem, exp.ColumnDef):
                type_name = self._normalize_type(elem.find(exp.DataType).this)
                columns.append(
                    Column(
                        name=elem.name.lower(),
                        type_name=type_name,
                        sort=_sort_for_type(type_name),
                    )
                )
            elif isinstance(elem, exp.PrimaryKey):
                key_columns = [c.name.lower() for c in elem.expressions]
            elif isinstance(elem, exp.ForeignKey):
                local = [c.name.lower() for c in elem.expressions]
                ref = elem.find(exp.Reference)
                ref_table = ref.this.this.name.lower()
                ref_cols = [c.name.lower() for c in ref.this.expressions]
                fks.append((local, ref_table, ref_cols))

        # column-level PRIMARY KEY
        if not key_columns:
            for elem in schema.expressions:
                if isinstance(elem, exp.ColumnDef) and elem.find(
                    exp.PrimaryKeyColumnConstraint
                ):
                    key_columns = [elem.name.lower()]

        domains = [self._domain(table_name, c.name, c.type_name) for c in columns]
        sort, ctor, accessors = make_tuple_sort(table_name, columns)
        bag = z3.Array(table_name, sort, z3.IntSort())
        rel = Relation(
            name=table_name,
            columns=columns,
            tuple_sort=sort,
            constructor=ctor,
            accessors=accessors,
            bag=bag,
            domains=domains,
            key_columns=key_columns,
        )
        self.model.tables[table_name] = rel

        # multiplicity bound: 0 <= bag[t] <= M on-domain, 0 off-domain
        self._bound_bag(rel)
        if key_columns:
            self._add_primary_key(rel)
        for local, ref_table, ref_cols in fks:
            self._add_foreign_key(rel, local, ref_table, ref_cols)

    def _compile_create_index(self, create: exp.Create) -> None:
        # An index is a physical access hint; it imposes no logical constraint
        # on the bag encoding, so it is parsed and intentionally ignored.
        index = create.this
        _ = index.name

    # -- relational constraints ---------------------------------------------
    def _bound_bag(self, rel: Relation) -> None:
        M = self.model.multiplicity
        rows = self._enumerate(rel)
        for vals, term in rows:
            self.solver.add(rel.bag[term] >= 0, rel.bag[term] <= M)
        # Off-domain tuples are forced to zero.
        cols = rel.columns
        vars_ = [z3.Const(f"{rel.name}_v{i}", c.sort) for i, c in enumerate(cols)]
        in_dom = z3.And(
            *[
                z3.Or(*[v == _to_z3(d, cols[i].type_name) for d in rel.domains[i]])
                for i, v in enumerate(vars_)
            ]
        )
        self.solver.add(
            z3.ForAll(
                vars_,
                z3.Implies(z3.Not(in_dom), rel.bag[rel.constructor(*vars_)] == 0),
            )
        )

    def _add_primary_key(self, rel: Relation) -> None:
        key_idx = [rel.columns.index(self._col(rel, k)) for k in rel.key_columns]
        rows = self._enumerate(rel)
        groups: dict[tuple, list[z3.ExprRef]] = {}
        for vals, term in rows:
            groups.setdefault(tuple(vals[i] for i in key_idx), []).append(term)
        for terms in groups.values():
            self.solver.add(z3.Sum([rel.bag[t] for t in terms]) <= 1)

    def _add_foreign_key(
        self, rel: Relation, local: list[str], ref_table: str, ref_cols: list[str]
    ) -> None:
        ref = self.model.tables.get(ref_table)
        if ref is None:
            raise UnsupportedSQL(f"foreign key references unknown table {ref_table!r}")
        local_idx = [rel.columns.index(self._col(rel, c)) for c in local]
        ref_idx = [ref.columns.index(self._col(ref, c)) for c in ref_cols]

        local_rows = self._enumerate(rel)
        ref_rows = self._enumerate(ref)
        local_by_key: dict[tuple, list[z3.ExprRef]] = {}
        for vals, term in local_rows:
            local_by_key.setdefault(tuple(vals[i] for i in local_idx), []).append(term)
        ref_by_key: dict[tuple, list[z3.ExprRef]] = {}
        for vals, term in ref_rows:
            ref_by_key.setdefault(tuple(vals[i] for i in ref_idx), []).append(term)

        for key, local_terms in local_by_key.items():
            local_sum = z3.Sum([rel.bag[t] for t in local_terms])
            ref_sum = z3.Sum([ref.bag[t] for t in ref_by_key.get(key, [])])
            self.solver.add(z3.Implies(local_sum > 0, ref_sum > 0))

    @staticmethod
    def _col(rel: Relation, name: str) -> Column:
        for c in rel.columns:
            if c.name == name:
                return c
        raise UnsupportedSQL(f"unknown column {name!r} in {rel.name!r}")

    # -- query compilation ---------------------------------------------------
    def compile_candidate(self, candidate_sql: str) -> None:
        query = sqlglot.parse_one(candidate_sql, read=self.dialect)
        self._compile_candidate(query)

    def _compile_candidate(self, query: exp.Expr) -> None:
        # WITH ... AS -> named intermediate relations (CTEs).
        with_ = query.args.get("with_")
        if with_ is not None:
            for cte in with_.expressions:
                name = cte.alias.lower()
                self.model.aliases[name] = self._compile_select(cte.this, name)

        self.model.result = self._compile_select(query, "result")

    def _resolve_relation(self, name: str) -> Relation:
        return self.model.tables.get(name) or self.model.aliases.get(name)  # type: ignore[return-value]

    @staticmethod
    def _exposed_name(table: exp.Table) -> str:
        return table.alias_or_name.lower()

    @staticmethod
    def _join_kind(join: exp.Join) -> str:
        side = (join.side or "").upper()
        kind = (join.kind or "").upper()
        if side == "LEFT":
            return "LEFT"
        if side == "RIGHT":
            return "RIGHT"
        if side == "FULL":
            return "FULL"
        if kind == "CROSS":
            return "CROSS"
        return "INNER"

    def _join_cond(
        self,
        join: exp.Join,
        left_sources: list[tuple[Relation, str]],
        right_rel: Relation,
        right_ename: str,
    ) -> exp.Expression | None:
        on = join.args.get("on")
        if on is not None:
            if isinstance(on, exp.Boolean) and on.this is True:
                return None
            return on

        using = join.args.get("using")
        method = (join.method or "").upper()
        if method != "NATURAL" and not using:
            return None

        if len(left_sources) != 1:
            raise UnsupportedSQL("USING / NATURAL joins require a single left relation")
        left_rel, left_ename = left_sources[0]

        if method == "NATURAL":
            right_cols = {c.name for c in right_rel.columns}
            cols = [c.name for c in left_rel.columns if c.name in right_cols]
        else:
            cols = [u.name for u in using]

        conds = [
            exp.EQ(
                this=exp.column(col, table=left_ename),
                expression=exp.column(col, table=right_ename),
            )
            for col in cols
        ]
        if not conds:
            return None
        return exp.and_(*conds)

    def _build_join_env(
        self, sources: list[tuple[Relation, str]]
    ) -> dict[str, z3.ExprRef]:
        col_to_names: dict[str, list[str]] = defaultdict(list)
        for rel, ename in sources:
            for c in rel.columns:
                col_to_names[c.name].append(ename)

        env: dict[str, z3.ExprRef] = {}
        for rel, ename in sources:
            for c in rel.columns:
                env[(ename, c.name)] = z3.Const(f"{ename}_{c.name}", c.sort)
        for rel, ename in sources:
            for c in rel.columns:
                if len(col_to_names[c.name]) == 1:
                    env[c.name] = env[(ename, c.name)]
        return env

    def _apply_join(
        self,
        left_rows: list[tuple[tuple, z3.ExprRef]],
        right_rows: list[tuple[tuple, z3.ExprRef]],
        left_sources: list[tuple[Relation, str]],
        right_source: tuple[Relation, str],
        kind: str,
        cond: exp.Expression | None,
        env: dict[str, z3.ExprRef],
    ) -> list[tuple[tuple, z3.ExprRef]]:
        right_rel, right_ename = right_source
        left_cols = [(ename, c) for rel, ename in left_sources for c in rel.columns]
        right_cols = [(right_ename, c) for c in right_rel.columns]

        cond_term = None
        if cond is not None:
            cond_term, _ = self._compile_expr(cond, env)

        def match(left_vals: tuple, right_vals: tuple) -> bool:
            if cond_term is None:
                return True
            subs = []
            for (ename, c), v in zip(left_cols, left_vals):
                if v is None:
                    raise UnsupportedSQL("NULL-padded column in join condition")
                subs.append((env[(ename, c.name)], _to_z3(v, c.type_name)))
            for (ename, c), v in zip(right_cols, right_vals):
                subs.append((env[(ename, c.name)], _to_z3(v, c.type_name)))
            ground = z3.simplify(z3.substitute(cond_term, subs))
            if z3.is_true(ground):
                return True
            if z3.is_false(ground):
                return False
            raise UnsupportedSQL("join condition did not ground to a literal")

        def has_match(mult_terms: list[z3.ExprRef]) -> z3.ExprRef:
            # 1 when any matching counterpart tuple has positive multiplicity,
            # else 0. Null-padding must account for the multiplicity of the
            # matching side, not just the presence of a value in the domain.
            return z3.If(z3.Sum(mult_terms) > 0, 1, 0)

        result: list[tuple[tuple, z3.ExprRef]] = []
        for lvals, lmult in left_rows:
            right_mults: list[z3.ExprRef] = []
            for rvals, rmult in right_rows:
                if match(lvals, rvals):
                    right_mults.append(rmult)
                    result.append((lvals + rvals, lmult * rmult))
            if kind in ("LEFT", "FULL"):
                pad = (None,) * len(right_cols)
                hm = has_match(right_mults)
                result.append((lvals + pad, lmult * (1 - hm)))

        if kind in ("RIGHT", "FULL"):
            pad = (None,) * len(left_cols)
            for rvals, rmult in right_rows:
                left_mults: list[z3.ExprRef] = []
                for lvals, lmult in left_rows:
                    if match(lvals, rvals):
                        left_mults.append(lmult)
                hm = has_match(left_mults)
                result.append((pad + rvals, rmult * (1 - hm)))

        return result

    def _compile_select(self, select: exp.Select, name: str) -> Relation:
        from_ = select.args.get("from_")
        if from_ is None:
            raise UnsupportedSQL("FROM-less queries are not supported yet")

        base = self._resolve_relation(from_.this.name.lower())
        if base is None:
            raise UnsupportedSQL(f"unknown relation in FROM: {from_.this.name}")

        sources: list[tuple[Relation, str]] = [(base, self._exposed_name(from_.this))]
        join_specs: list[tuple[str, exp.Expression | None]] = []
        for join in select.args.get("joins") or []:
            rel = self._resolve_relation(join.this.name.lower())
            if rel is None:
                raise UnsupportedSQL(f"unknown relation in JOIN: {join.this.name}")
            ename = self._exposed_name(join.this)
            kind = self._join_kind(join)
            cond = self._join_cond(join, sources, rel, ename)
            join_specs.append((kind, cond))
            sources.append((rel, ename))

        env = self._build_join_env(sources)

        # Compile projection expressions.
        out_specs: list[tuple[str, z3.ExprRef, str]] = []
        for e in select.expressions:
            alias = (e.alias or e.sql()).lower()
            term, tname = self._compile_expr(e, env)
            out_specs.append((alias, term, tname))

        where = select.args.get("where")
        where_term, _ = self._compile_expr(where.this, env) if where else (None, None)

        # Evaluate the projection over every concrete tuple of the joined sources.
        row_lists = [self._enumerate(rel) for rel, _ in sources]
        current = [(vals, sources[0][0].bag[t]) for vals, t in row_lists[0]]
        for i, (kind, cond) in enumerate(join_specs, start=1):
            right_rel = sources[i][0]
            right_rows = [(vals, right_rel.bag[t]) for vals, t in row_lists[i]]
            current = self._apply_join(
                current,
                right_rows,
                sources[:i],
                sources[i],
                kind,
                cond,
                env,
            )

        col_sources = [(ename, c) for rel, ename in sources for c in rel.columns]
        produced: dict[tuple, list[z3.ExprRef]] = {}
        for combined_vals, mult in current:
            subs = []
            for (ename, c), v in zip(col_sources, combined_vals):
                if v is not None:
                    subs.append((env[(ename, c.name)], _to_z3(v, c.type_name)))
            if where_term is not None:
                cond = z3.simplify(z3.substitute(where_term, subs))
                if z3.is_false(cond):
                    continue
                if not z3.is_true(cond):
                    raise UnsupportedSQL("WHERE clause did not ground to a literal")
            ov = tuple(
                z3_to_python_value(z3.substitute(term, subs))
                for _, term, _ in out_specs
            )
            produced.setdefault(ov, []).append(mult)

        out_columns = [
            Column(name=alias, type_name=tname, sort=_sort_for_type(tname))
            for alias, _, tname in out_specs
        ]
        out_sort, ctor, accessors = make_tuple_sort(name, out_columns)
        out_bag = z3.Array(name, out_sort, z3.IntSort())

        # Bounded output domain: product of the per-column produced values.
        col_sets = [sorted({ov[i] for ov in produced}) for i in range(len(out_columns))]
        out_domains = col_sets
        out_rel = Relation(
            name=name,
            columns=out_columns,
            tuple_sort=out_sort,
            constructor=ctor,
            accessors=accessors,
            bag=out_bag,
            domains=out_domains,
        )

        # bag semantics: out[o] == sum of multiplicities of tuples producing o
        for o in itertools.product(*col_sets):
            terms = produced.get(o, [])
            out_terms = [_to_z3(v, c.type_name) for v, c in zip(o, out_columns)]
            self.solver.add(out_bag[ctor(*out_terms)] == z3.Sum(terms))
        return out_rel
