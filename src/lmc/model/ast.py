"""Typed expression AST shared by the concrete evaluator and the SMT compiler.

JSON expressions are parsed into :class:`Node` trees by :func:`parse_expr`.  Every node carries
its static type (``Bool``, ``Int``, ``Rational`` or ``Enum``) and unit.  Parsing fails loudly on
unknown operators, unresolved names, type errors and unit mismatches; nothing is silently
ignored.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

BOOL = "Bool"
INT = "Int"
RATIONAL = "Rational"
ENUM = "Enum"
NUMERIC = (INT, RATIONAL)

DIMENSIONLESS = "1"
NO_UNIT = "-"

ROUND_MODES = ("floor", "ceil", "half_up")

LOGIC_OPS = {"and", "or", "not", "implies"}
COMPARE_OPS = {"eq", "neq", "lt", "le", "gt", "ge"}
ARITH_OPS = {"add", "sub", "mul", "div", "mod", "min", "max", "neg"}
OTHER_OPS = {"const", "var", "ite", "round", "reunit", "in"}
ALL_OPS = LOGIC_OPS | COMPARE_OPS | ARITH_OPS | OTHER_OPS


class ModelError(ValueError):
    """Raised for any structural, reference, type or unit error in a model or check."""


@dataclass(frozen=True)
class SymbolInfo:
    """Static information about a name that expressions may reference."""

    name: str
    type: str
    unit: str
    enum_values: tuple[str, ...] | None = None
    kind: str = "input"  # input | constant | derived | layer
    constant_value: Any = None


@dataclass(frozen=True)
class Node:
    op: str
    type: str
    unit: str
    args: tuple[Node, ...] = ()
    value: Any = None  # const value, var name
    enum_values: tuple[str, ...] | None = None
    params: Mapping[str, Any] = field(default_factory=dict)
    is_const: bool = False

    def free_vars(self) -> set[str]:
        out: set[str] = set()
        stack: list[Node] = [self]
        while stack:
            n = stack.pop()
            if n.op == "var":
                out.add(n.value)
            stack.extend(n.args)
        return out


def _parse_const_value(raw: dict[str, Any]) -> tuple[str, Any]:
    value = raw.get("value")
    declared = raw.get("type")
    if isinstance(value, bool):
        if declared not in (None, BOOL):
            raise ModelError(f"const {value!r} declared as {declared}")
        return BOOL, value
    if declared == RATIONAL:
        if isinstance(value, dict):
            return RATIONAL, Fraction(int(value["num"]), int(value["den"]))
        if isinstance(value, int | str):
            return RATIONAL, Fraction(str(value))
        raise ModelError(f"invalid Rational const {value!r} (floats are not allowed)")
    if isinstance(value, int):
        if declared not in (None, INT):
            raise ModelError(f"const {value!r} declared as {declared}")
        return INT, value
    if isinstance(value, float):
        raise ModelError(f"floating point const {value!r} is not allowed; use Rational")
    if isinstance(value, str):
        return ENUM, value
    raise ModelError(f"unsupported const value {value!r}")


def _unit_of_const(raw: dict[str, Any], typ: str) -> str:
    if typ in (BOOL, ENUM):
        return NO_UNIT
    unit = raw.get("unit", DIMENSIONLESS)
    if not isinstance(unit, str) or not unit:
        raise ModelError(f"invalid unit {unit!r}")
    return unit


def _require_same_unit(op: str, a: Node, b: Node) -> None:
    if a.type in (BOOL, ENUM) or b.type in (BOOL, ENUM):
        return
    if a.unit != b.unit:
        raise ModelError(f"unit mismatch in '{op}': {a.unit!r} vs {b.unit!r}")


def _numeric_result(a: Node, b: Node) -> str:
    return RATIONAL if RATIONAL in (a.type, b.type) else INT


def _unify_enum_const(a: Node, b: Node) -> tuple[Node, Node]:
    """Resolve an untyped enum literal against the enum type of the other operand."""

    def resolve(lit: Node, other: Node) -> Node:
        if other.enum_values is None:
            raise ModelError(f"enum literal {lit.value!r} compared with non-enum expression")
        if lit.value not in other.enum_values:
            raise ModelError(f"enum literal {lit.value!r} not in {list(other.enum_values)}")
        return Node("const", ENUM, NO_UNIT, value=lit.value, enum_values=other.enum_values,
                    is_const=True)

    if a.op == "const" and a.type == ENUM and a.enum_values is None:
        a = resolve(a, b)
    if b.op == "const" and b.type == ENUM and b.enum_values is None:
        b = resolve(b, a)
    return a, b


def parse_expr(
    raw: Any,
    lookup: Callable[[str], SymbolInfo],
    where: str,
    const_lookup: Callable[[str], Any] | None = None,
) -> Node:
    """Parse and type-check a JSON expression.

    ``lookup`` resolves a variable name to its :class:`SymbolInfo` or raises ``KeyError``.
    ``where`` is a human readable location used in error messages.
    """

    def fail(msg: str) -> ModelError:
        return ModelError(f"{where}: {msg}")

    def p(r: Any) -> Node:
        if not isinstance(r, dict) or "op" not in r:
            raise fail(f"expression must be an object with 'op', got {r!r}")
        op = r["op"]
        if op not in ALL_OPS:
            raise fail(f"unknown operator {op!r}")
        args_raw = r.get("args", [])
        if not isinstance(args_raw, list):
            raise fail(f"'{op}' args must be a list")

        if op == "const":
            typ, val = _parse_const_value(r)
            return Node("const", typ, _unit_of_const(r, typ), value=val, is_const=True)
        if op == "var":
            name = r.get("name")
            if not isinstance(name, str):
                raise fail("var requires a string 'name'")
            try:
                info = lookup(name)
            except KeyError:
                raise fail(f"unresolved variable {name!r}") from None
            return Node("var", info.type, info.unit, value=name, enum_values=info.enum_values,
                        is_const=info.kind == "constant")

        args = tuple(p(a) for a in args_raw)
        all_const = all(a.is_const for a in args)

        if op in ("and", "or"):
            if len(args) < 1:
                raise fail(f"'{op}' needs at least one argument")
            for a in args:
                if a.type != BOOL:
                    raise fail(f"'{op}' argument must be Bool, got {a.type}")
            return Node(op, BOOL, NO_UNIT, args, is_const=all_const)
        if op == "not":
            if len(args) != 1 or args[0].type != BOOL:
                raise fail("'not' needs exactly one Bool argument")
            return Node(op, BOOL, NO_UNIT, args, is_const=all_const)
        if op == "implies":
            if len(args) != 2 or any(a.type != BOOL for a in args):
                raise fail("'implies' needs two Bool arguments")
            return Node(op, BOOL, NO_UNIT, args, is_const=all_const)
        if op in COMPARE_OPS:
            if len(args) != 2:
                raise fail(f"'{op}' needs exactly two arguments")
            a, b = _unify_enum_const(*args)
            if op in ("eq", "neq"):
                if a.type == ENUM or b.type == ENUM:
                    if a.type != ENUM or b.type != ENUM or a.enum_values != b.enum_values:
                        raise fail(f"'{op}' between incompatible enums")
                elif a.type == BOOL or b.type == BOOL:
                    if a.type != b.type:
                        raise fail(f"'{op}' between Bool and {b.type if a.type == BOOL else a.type}")
                else:
                    _require_same_unit(op, a, b)
            else:
                if a.type not in NUMERIC or b.type not in NUMERIC:
                    raise fail(f"'{op}' needs numeric arguments")
                _require_same_unit(op, a, b)
            return Node(op, BOOL, NO_UNIT, (a, b), is_const=all_const)
        if op == "in":
            if len(args) != 1 or args[0].type != ENUM or args[0].enum_values is None:
                raise fail("'in' needs one Enum argument")
            values = r.get("values")
            if not isinstance(values, list) or not values:
                raise fail("'in' needs a non-empty 'values' list")
            for v in values:
                if v not in args[0].enum_values:
                    raise fail(f"'in' value {v!r} not in {list(args[0].enum_values)}")
            return Node(op, BOOL, NO_UNIT, args, params={"values": tuple(values)},
                        is_const=all_const)
        if op == "ite":
            if len(args) != 3 or args[0].type != BOOL:
                raise fail("'ite' needs (Bool, then, else)")
            t, e = _unify_enum_const(args[1], args[2])
            if t.type == ENUM or e.type == ENUM:
                if t.enum_values != e.enum_values:
                    raise fail("'ite' branches have different enum types")
                return Node(op, ENUM, NO_UNIT, (args[0], t, e), enum_values=t.enum_values,
                            is_const=all_const)
            if t.type == BOOL or e.type == BOOL:
                if t.type != e.type:
                    raise fail("'ite' branches have different types")
                return Node(op, BOOL, NO_UNIT, (args[0], t, e), is_const=all_const)
            _require_same_unit(op, t, e)
            return Node(op, _numeric_result(t, e), t.unit, (args[0], t, e), is_const=all_const)
        if op in ("add", "sub", "min", "max"):
            if len(args) < 2:
                raise fail(f"'{op}' needs at least two arguments")
            for a in args:
                if a.type not in NUMERIC:
                    raise fail(f"'{op}' argument must be numeric, got {a.type}")
                _require_same_unit(op, args[0], a)
            typ = RATIONAL if any(a.type == RATIONAL for a in args) else INT
            return Node(op, typ, args[0].unit, args, is_const=all_const)
        if op == "neg":
            if len(args) != 1 or args[0].type not in NUMERIC:
                raise fail("'neg' needs one numeric argument")
            return Node(op, args[0].type, args[0].unit, args, is_const=all_const)
        if op == "mul":
            if len(args) < 2:
                raise fail("'mul' needs at least two arguments")
            for a in args:
                if a.type not in NUMERIC:
                    raise fail(f"'mul' argument must be numeric, got {a.type}")
            nonconst = [a for a in args if not a.is_const]
            if len(nonconst) > 1:
                raise fail("'mul' of two non-constant expressions is non-linear and not supported")
            units = [a.unit for a in args if a.unit != DIMENSIONLESS]
            unit = "*".join(units) if units else DIMENSIONLESS
            typ = RATIONAL if any(a.type == RATIONAL for a in args) else INT
            return Node(op, typ, unit, args, is_const=all_const)
        if op in ("div", "mod"):
            if len(args) != 2 or any(a.type not in NUMERIC for a in args):
                raise fail(f"'{op}' needs two numeric arguments")
            num, den = args
            if not den.is_const:
                raise fail(f"'{op}' divisor must be a constant expression")
            if const_lookup is not None:
                from lmc.evaluator.concrete import eval_node

                dv = eval_node(den, const_lookup)
                if dv <= 0:
                    raise fail(f"'{op}' divisor must be positive, got {dv}")
            if op == "mod" and (num.type != INT or den.type != INT):
                raise fail("'mod' needs Int arguments")
            if den.unit == DIMENSIONLESS:
                unit = num.unit
            elif den.unit == num.unit:
                unit = DIMENSIONLESS if op == "div" else num.unit
            else:
                unit = f"{num.unit}/({den.unit})"
            typ = _numeric_result(num, den)
            return Node(op, typ, unit, args, is_const=all_const)
        if op == "round":
            if len(args) != 1 or args[0].type not in NUMERIC:
                raise fail("'round' needs one numeric argument")
            mode = r.get("mode")
            step = r.get("step", 1)
            if mode not in ROUND_MODES:
                raise fail(f"'round' mode must be one of {ROUND_MODES}")
            if not isinstance(step, int) or isinstance(step, bool) or step <= 0:
                raise fail("'round' step must be a positive integer")
            return Node(op, INT, args[0].unit, args, params={"mode": mode, "step": step},
                        is_const=all_const)
        if op == "reunit":
            if len(args) != 1 or args[0].type not in NUMERIC:
                raise fail("'reunit' needs one numeric argument")
            to = r.get("to")
            reason = r.get("reason")
            if not isinstance(to, str) or not to:
                raise fail("'reunit' needs a target unit 'to'")
            if not isinstance(reason, str) or not reason.strip():
                raise fail("'reunit' needs a non-empty 'reason' (unit conversions must be justified)")
            return Node(op, args[0].type, to, args,
                        params={"reason": reason, "sources": tuple(r.get("sources", []))},
                        is_const=all_const)
        raise fail(f"operator {op!r} not implemented")  # pragma: no cover

    return p(raw)
