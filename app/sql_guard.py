"""Check model-written SQL on its syntax tree before it can run."""
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify

SCHEMA = "analytics"
# Anything outside this list is refused, including every function not named here.
ALLOWED = {
    exp.Select, exp.From, exp.Join, exp.Table, exp.TableAlias, exp.Column, exp.Identifier, exp.Alias, exp.Star,
    exp.Where, exp.Group, exp.Having, exp.Order, exp.Ordered, exp.Limit, exp.Distinct, exp.With, exp.CTE,
    exp.Subquery, exp.Paren, exp.Tuple, exp.Literal, exp.Placeholder, exp.Null, exp.Boolean, exp.Var, exp.Interval,
    exp.And, exp.Or, exp.Not, exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.In, exp.Is,
    exp.Like, exp.ILike, exp.Exists, exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Neg, exp.Case, exp.If,
    exp.Cast, exp.DataType, exp.DataTypeParam, exp.Coalesce, exp.Nullif, exp.Round, exp.Abs, exp.Lower, exp.Upper,
    exp.Sum, exp.Avg, exp.Count, exp.Min, exp.Max, exp.Filter, exp.Window, exp.WindowSpec,
    exp.RowNumber, exp.Rank, exp.DenseRank, exp.Lag, exp.Lead,
    exp.Concat, exp.DPipe, exp.Extract, exp.TimestampTrunc, exp.DateTrunc, exp.TimeToStr, exp.ToChar,
}
CAST_TYPES = {exp.DataType.Type[name] for name in (
    "DATE", "TIMESTAMP", "INT", "BIGINT", "DECIMAL", "DOUBLE", "FLOAT", "TEXT", "VARCHAR", "BOOLEAN")}
COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.In, exp.Like, exp.ILike)
NAME = re.compile(r"[^\W\d]\w{0,62}")
MAX_SQL_CHARS = 4000
MAX_JOINED_COLUMNS = 4  # In text joined with || or CONCAT. Doubling a text again and again would fill the memory.


class UnsafeQuery(ValueError):
    """The query may not run. The message is only shown to the model."""


def check(sql: str, params: dict, views: dict[str, dict], max_rows: int) -> tuple[str, dict, list[str]]:
    """Return runnable SQL, its bind parameters and the filters in readable form."""
    if not isinstance(sql, str) or not sql.strip() or len(sql) > MAX_SQL_CHARS:
        raise UnsafeQuery("sql must be one short SELECT")
    if not isinstance(params, dict) or not all(
            isinstance(key, str) and NAME.fullmatch(key) and isinstance(value, (str, int, float, bool))
            for key, value in params.items()):
        raise UnsafeQuery("params must map names to plain values")
    try:
        statements = sqlglot.parse(sql, read="postgres")
    except (SqlglotError, RecursionError) as exc:
        raise UnsafeQuery(f"syntax error: {str(exc)[:200]}") from exc
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise UnsafeQuery("exactly one SELECT is allowed")
    tree = statements[0]
    check_nodes(tree)
    check_tables(tree, views)
    schema = {SCHEMA: {name: {column: item["type"] for column, item in view["columns"].items()}
                       for name, view in views.items()}}
    try:
        tree = qualify(tree, schema=schema, dialect="postgres", db=SCHEMA)
    except (SqlglotError, RecursionError) as exc:
        raise UnsafeQuery(f"unknown or ambiguous column: {str(exc)[:200]}") from exc
    check_nodes(tree)  # Again: a reference to a whole row only shows after names are resolved.
    check_columns(tree)
    params = bind(tree, dict(params))
    limit = tree.args.get("limit")
    if limit is None or int(limit.expression.name) > max_rows:
        tree = tree.limit(max_rows + 1)  # One extra row shows that the result was cut.
    conditions = describe(tree, params, views)
    ignore_case(tree, views)
    names = "|".join(map(re.escape, params)) or r"(?!)"
    # Other percent signs are data, not placeholders of the database driver.
    return re.sub(rf"%(?!\((?:{names})\)s)", "%%", tree.sql("postgres")), params, conditions


def check_nodes(tree: exp.Expression) -> None:
    if sum(column.find_ancestor(exp.Concat, exp.DPipe) is not None
           for column in tree.find_all(exp.Column)) > MAX_JOINED_COLUMNS:
        raise UnsafeQuery("too many columns are joined into text")
    for node in tree.walk():
        if type(node) not in ALLOWED:
            name = node.name if isinstance(node, exp.Anonymous) else type(node).__name__
            raise UnsafeQuery(f"{name} is not allowed")
        if isinstance(node, exp.Identifier) and not NAME.fullmatch(node.name):
            raise UnsafeQuery("names may only contain letters, digits and underscores")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise UnsafeQuery("recursive queries are not allowed")
        if isinstance(node, exp.Cast) and node.to.this not in CAST_TYPES:
            raise UnsafeQuery("this cast is not allowed")
        if isinstance(node, exp.Limit) and not (isinstance(node.expression, exp.Literal) and node.expression.is_int):
            raise UnsafeQuery("LIMIT must be a number")


def check_tables(tree: exp.Expression, views: dict) -> None:
    ctes = {cte.alias for cte in tree.find_all(exp.CTE)}
    if ctes & set(views):
        raise UnsafeQuery("a WITH name must differ from the view names")
    tables = list(tree.find_all(exp.Table))
    for table in tables:
        if not isinstance(table.this, exp.Identifier) or table.catalog or table.db not in ("", SCHEMA):
            raise UnsafeQuery(f"table {table.name} is not allowed")
        if table.name not in views and not (table.name in ctes and not table.db):
            raise UnsafeQuery(f"table {table.name} is not allowed")
    if not any(table.name in views for table in tables):
        raise UnsafeQuery("the query must read a view")


def check_columns(tree: exp.Expression) -> None:
    """After qualification a bare name must be a result alias. Otherwise it could be a whole row."""
    for column in tree.find_all(exp.Column):
        if not column.table:
            select = column.find_ancestor(exp.Select)
            sources = {item.alias_or_name for item in tree.find_all(exp.Table, exp.Subquery)}
            if column.name in sources or column.name not in select.named_selects:
                raise UnsafeQuery(f"unknown column {column.name}")


def bind(tree: exp.Expression, params: dict) -> dict:
    """Move compared text values into parameters and require a value for every placeholder."""
    for literal in list(tree.find_all(exp.Literal)):
        if literal.is_string and isinstance(literal.parent, COMPARISONS):
            name = next((key for key, value in params.items() if value == literal.this and isinstance(value, str)),
                        f"auto_{len(params) + 1}")
            params[name] = literal.this
            literal.replace(exp.Placeholder(this=name))
    used = {node.name for node in tree.find_all(exp.Placeholder)}
    if used != set(params):
        raise UnsafeQuery(f"placeholders and params differ: {sorted(used ^ set(params))}")
    return params


def ignore_case(tree: exp.Expression, views: dict) -> None:
    """Match text whatever its case: people rarely type names exactly as stored."""
    text = {name for view in views.values() for name, item in view["columns"].items() if item["type"] == "text"}
    for node in list(tree.find_all(exp.EQ, exp.NEQ, exp.In)):
        others = node.expressions if isinstance(node, exp.In) else [node.expression]
        sides = [node.this, *others]
        if (any(isinstance(side, exp.Column) and side.name in text for side in sides)
                and all(isinstance(side, (exp.Column, exp.Placeholder)) for side in sides)
                and any(isinstance(side, exp.Placeholder) for side in sides)):
            for side in sides:
                side.replace(exp.Lower(this=side.copy()))


def describe(tree: exp.Expression, params: dict, views: dict) -> list[str]:
    """List the filters with friendly column names, for the reader to check the figures."""
    labels = {name: item["description"] for view in views.values() for name, item in view["columns"].items()}

    def friendly(node):
        if isinstance(node, exp.Column):
            return exp.Var(this=labels.get(node.name, node.name))
        if isinstance(node, exp.Placeholder):
            return exp.Var(this=str(params[node.name]))
        if isinstance(node, exp.Cast):
            return friendly(node.this)
        if isinstance(node, exp.Literal):
            return exp.Var(this=node.name)
        return node

    found = []
    for scope in tree.find_all(exp.Where):
        for node in scope.find_all(*COMPARISONS):
            if node.find(exp.Placeholder, exp.Literal) and node.find_ancestor(exp.Where) is scope:
                negated = "NOT " if isinstance(node.parent, exp.Not) else ""
                text = negated + node.copy().transform(friendly).sql("postgres")
                if text not in found:
                    found.append(text)
    return found
