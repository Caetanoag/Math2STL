import ast
import re
from collections.abc import Callable
from keyword import iskeyword
from tokenize import TokenError

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    standard_transformations,
    stringify_expr,
)

TRANSFORMATIONS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)

_FUNCTIONS = {
    name: getattr(sp, name)
    for name in (
        "sin",
        "cos",
        "tan",
        "cot",
        "sec",
        "csc",
        "asin",
        "acos",
        "atan",
        "atan2",
        "sinh",
        "cosh",
        "tanh",
        "asinh",
        "acosh",
        "atanh",
        "exp",
        "log",
        "ln",
        "sqrt",
        "cbrt",
        "Abs",
        "floor",
        "ceiling",
        "sign",
        "Min",
        "Max",
        "Mod",
        "Heaviside",
        "Piecewise",
        "Eq",
        "Ne",
        "factorial",
        "factorial2",
        "gamma",
        "erf",
        "erfc",
        "re",
        "im",
        "conjugate",
    )
}
_FUNCTIONS["abs"] = sp.Abs
_CONSTANTS = {
    name: getattr(sp, name)
    for name in ("pi", "E", "I", "oo", "zoo", "nan", "EulerGamma", "GoldenRatio")
}
_NUMBER_TYPES = {"Integer": sp.Integer, "Float": sp.Float, "Rational": sp.Rational}
_TOKEN_NAMES = {**_FUNCTIONS, **_CONSTANTS, **_NUMBER_TYPES, "Symbol": sp.Symbol}
_DECIMAL = re.compile(r"(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _binary(operator: ast.operator, left: sp.Basic, right: sp.Basic) -> sp.Basic:
    # Keep operations that can restrict the domain, such as x/x or sqrt(x)**2.
    match operator:
        case ast.Add():
            return sp.Add(left, right, evaluate=False)
        case ast.Sub():
            return sp.Add(left, sp.Mul(-1, right, evaluate=False), evaluate=False)
        case ast.Mult():
            return sp.Mul(left, right, evaluate=False)
        case ast.Div():
            return sp.Mul(left, sp.Pow(right, -1, evaluate=False), evaluate=False)
        case ast.Pow():
            return sp.Pow(left, right, evaluate=False)
        case ast.Mod():
            return sp.Mod(left, right, evaluate=False)
    raise ValueError("Unsupported mathematical operator.")


_RELATIONS = {
    ast.Lt: sp.Lt,
    ast.LtE: sp.Le,
    ast.Gt: sp.Gt,
    ast.GtE: sp.Ge,
    ast.Eq: sp.Eq,
    ast.NotEq: sp.Ne,
}


def _call(
    name: str, operands: list[ast.expr], symbols: dict[str, sp.Symbol]
) -> sp.Basic:
    if name in _NUMBER_TYPES:
        return _number(name, operands, symbols)
    if (
        name == "Symbol"
        and len(operands) == 1
        and isinstance(operands[0], ast.Constant)
    ):
        raise ValueError(f"Undeclared variable {operands[0].value!r}.")
    if name in _FUNCTIONS:
        return _FUNCTIONS[name](
            *(_build_expression(operand, symbols) for operand in operands),
            evaluate=False,
        )
    raise ValueError(f"Unsupported mathematical function {name!r}.")


def _number(
    name: str, operands: list[ast.expr], symbols: dict[str, sp.Symbol]
) -> sp.Expr:
    if name == "Float":
        if len(operands) == 1 and isinstance(operands[0], ast.Constant):
            value = operands[0].value
            if isinstance(value, str) and _DECIMAL.fullmatch(value):
                return sp.Float(value)
    else:
        values = tuple(
            arg.value
            if isinstance(arg, ast.Constant)
            else _build_expression(arg, symbols)
            for arg in operands
        )
        if len(values) == (2 if name == "Rational" else 1) and all(
            isinstance(value, (int, sp.Integer)) for value in values
        ):
            return _NUMBER_TYPES[name](*values)
    raise ValueError(f"Invalid numeric literal for {name}.")


def _build_expression(node: ast.expr, symbols: dict[str, sp.Symbol]) -> sp.Basic:
    match node:
        case ast.Name(id=name):
            value = symbols.get(name, _CONSTANTS.get(name))
            if value is None:
                raise ValueError(f"Undeclared variable {name!r}.")
            return value
        case ast.Call(func=ast.Name(id=name), args=operands, keywords=[]):
            return _call(name, operands, symbols)
        case ast.BinOp(left=left, op=op, right=right):
            return _binary(
                op, _build_expression(left, symbols), _build_expression(right, symbols)
            )
        case ast.UnaryOp(op=ast.UAdd(), operand=operand):
            return _build_expression(operand, symbols)
        case ast.UnaryOp(op=ast.USub(), operand=operand):
            return sp.Mul(-1, _build_expression(operand, symbols), evaluate=False)
        case _:
            return _build_condition(node, symbols)


def _build_condition(node: ast.expr, symbols: dict[str, sp.Symbol]) -> sp.Basic:
    match node:
        case ast.Compare(left=left, ops=[op], comparators=[right]) if (
            type(op) in _RELATIONS
        ):
            return _RELATIONS[type(op)](
                _build_expression(left, symbols), _build_expression(right, symbols)
            )
        case ast.Tuple(elts=elements):
            return sp.Tuple(
                *(_build_expression(element, symbols) for element in elements)
            )
        case ast.Constant(value=bool() as value):
            return sp.true if value else sp.false
    raise ValueError("Only scalar mathematical expressions are supported.")


def _parse_expression(right: str, symbols: dict[str, sp.Symbol]) -> sp.Expr:
    try:
        source = stringify_expr(right, symbols.copy(), _TOKEN_NAMES, TRANSFORMATIONS)
        expression = _build_expression(ast.parse(source, mode="eval").body, symbols)
    except (SyntaxError, TokenError, TypeError, RecursionError, ValueError) as error:
        raise ValueError(f"Invalid mathematical expression: {error}") from error
    if not isinstance(expression, sp.Expr):
        raise ValueError("Expected a single mathematical expression for the height.")
    if expression.has(sp.zoo):
        raise ValueError("A expressão contém infinito complexo.")
    return expression


def parse_equation(
    equation: str,
) -> tuple[str, list[str], sp.Expr, str, Callable[..., object]]:
    if "=" not in equation:
        raise ValueError("Equation must contain an '=' sign.")
    left, right = (part.strip() for part in equation.split("=", 1))

    match = re.match(r"^([a-zA-Z_]\w*)\s*\(([^)]*)\)$", left)
    if not match:
        raise ValueError(
            "Left side must be a valid function signature. "
            "Expected format: function_name(x, y, ...)"
        )

    function_name = match.group(1)
    raw_args = match.group(2).strip()
    var_names = [arg.strip() for arg in raw_args.split(",") if arg.strip()]

    if not all(var.isidentifier() and not iskeyword(var) for var in var_names):
        raise ValueError(f"Invalid variable name in signature: {var_names}")
    if len(var_names) != len(set(var_names)):
        raise ValueError(f"Duplicate variable names in signature: {var_names}")

    symbols = [sp.Symbol(name) for name in var_names]
    expression = _parse_expression(right, dict(zip(var_names, symbols, strict=True)))
    numeric_function = sp.lambdify(symbols, expression, modules=["numpy"])

    return function_name, var_names, expression, right, numeric_function
