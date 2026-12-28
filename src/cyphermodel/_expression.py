from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from re import compile as compile_pattern
from typing import TYPE_CHECKING, Any, Generic, NoReturn, TypeVar

from ._errors import ModelDefinitionError
from ._values import to_graph

if TYPE_CHECKING:
    from ._model import GraphModel

T = TypeVar("T")

_IDENTIFIER = compile_pattern(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(slots=True)
class Context:
    """Variables and parameters of the query an expression is compiled into."""

    variables: dict[type[GraphModel], str]
    parameters: dict[str, Any] = field(default_factory=dict)

    def variable(self, model: type[GraphModel]) -> str:
        for candidate, name in self.variables.items():
            if issubclass(candidate, model):
                return name
        raise ValueError(
            f"{model.__name__} is not part of this query, "
            f"which reads {', '.join(m.__name__ for m in self.variables)}"
        )

    def parameter(self, value: Any) -> str:
        name = f"p{len(self.parameters)}"
        self.parameters[name] = to_graph(value)
        return f"${name}"


def check_identifier(name: str, what: str) -> str:
    if not _IDENTIFIER.fullmatch(name):
        raise ModelDefinitionError(
            f"{what} {name!r} is not a plain identifier (letters, digits, _)"
        )
    return name


def quote(name: str) -> str:
    return f"`{check_identifier(name, 'name')}`"


def _operand(value: Any, context: Context) -> str:
    if isinstance(value, Property):
        return value.cypher(context)
    return context.parameter(value)


class Expression:
    __slots__ = ()

    def __bool__(self) -> NoReturn:
        raise TypeError(
            "a query expression has no truth value: pass it to where(), "
            "and combine expressions with and_(), or_(), not_() or & | ~"
        )


class Property(Expression, Generic[T]):
    """A property of a model, read on the class: `Person.born`."""

    __slots__ = ("model", "name")

    def __init__(self, model: type[GraphModel], name: str) -> None:
        self.model = model
        self.name = name

    def __repr__(self) -> str:
        return f"{self.model.__name__}.{self.name}"

    def cypher(self, context: Context) -> str:
        return f"{context.variable(self.model)}.{quote(self.name)}"

    def _compare(self, operator: str, other: Any) -> Predicate:
        return Comparison(self, operator, other)

    def __eq__(self, other: object) -> Predicate:  # type: ignore[override]
        if other is None:
            return self.is_null()
        return self._compare("=", other)

    def __ne__(self, other: object) -> Predicate:  # type: ignore[override]
        if other is None:
            return self.is_not_null()
        return self._compare("<>", other)

    __hash__ = None  # type: ignore[assignment]

    def __lt__(self, other: T | Property[T]) -> Predicate:
        return self._compare("<", other)

    def __le__(self, other: T | Property[T]) -> Predicate:
        return self._compare("<=", other)

    def __gt__(self, other: T | Property[T]) -> Predicate:
        return self._compare(">", other)

    def __ge__(self, other: T | Property[T]) -> Predicate:
        return self._compare(">=", other)

    def in_(self, values: Iterable[T]) -> Predicate:
        return self._compare("IN", list(values))

    def contains(self, value: str) -> Predicate:
        return self._compare("CONTAINS", value)

    def starts_with(self, value: str) -> Predicate:
        return self._compare("STARTS WITH", value)

    def ends_with(self, value: str) -> Predicate:
        return self._compare("ENDS WITH", value)

    def iequals(self, value: str) -> Predicate:
        return Comparison(self, "=", value, ignore_case=True)

    def icontains(self, value: str) -> Predicate:
        return Comparison(self, "CONTAINS", value, ignore_case=True)

    def istarts_with(self, value: str) -> Predicate:
        return Comparison(self, "STARTS WITH", value, ignore_case=True)

    def iends_with(self, value: str) -> Predicate:
        return Comparison(self, "ENDS WITH", value, ignore_case=True)

    def is_null(self) -> Predicate:
        return IsNull(self, negated=False)

    def is_not_null(self) -> Predicate:
        return IsNull(self, negated=True)

    def asc(self) -> Ordering:
        return Ordering(self, descending=False)

    def desc(self) -> Ordering:
        return Ordering(self, descending=True)


class Predicate(Expression):
    """A condition of a `where()` clause."""

    __slots__ = ()

    def cypher(self, context: Context) -> str:
        raise NotImplementedError

    def __and__(self, other: Predicate | bool) -> Predicate:
        return and_(self, other)

    def __or__(self, other: Predicate | bool) -> Predicate:
        return or_(self, other)

    def __invert__(self) -> Predicate:
        return not_(self)


class Comparison(Predicate):
    __slots__ = ("ignore_case", "left", "operator", "right")

    def __init__(
        self,
        left: Property[Any],
        operator: str,
        right: Any,
        *,
        ignore_case: bool = False,
    ) -> None:
        self.left = left
        self.operator = operator
        self.right = right
        self.ignore_case = ignore_case

    def cypher(self, context: Context) -> str:
        left = self.left.cypher(context)
        right = _operand(self.right, context)
        if self.ignore_case:
            left, right = f"toLower({left})", f"toLower({right})"
        return f"{left} {self.operator} {right}"


class IsNull(Predicate):
    __slots__ = ("negated", "property")

    def __init__(self, property: Property[Any], *, negated: bool) -> None:
        self.property = property
        self.negated = negated

    def cypher(self, context: Context) -> str:
        check = "IS NOT NULL" if self.negated else "IS NULL"
        return f"{self.property.cypher(context)} {check}"


class Logical(Predicate):
    __slots__ = ("operands", "operator")

    def __init__(self, operator: str, operands: tuple[Predicate, ...]) -> None:
        self.operator = operator
        self.operands = operands

    def cypher(self, context: Context) -> str:
        parts = [operand.cypher(context) for operand in self.operands]
        return "(" + f" {self.operator} ".join(parts) + ")"


class Not(Predicate):
    __slots__ = ("operand",)

    def __init__(self, operand: Predicate) -> None:
        self.operand = operand

    def cypher(self, context: Context) -> str:
        return f"NOT {self.operand.cypher(context)}"


@dataclass(frozen=True, slots=True)
class Ordering:
    """A sort key of an `order_by()` clause."""

    property: Property[Any]
    descending: bool

    def cypher(self, context: Context) -> str:
        return self.property.cypher(context) + (" DESC" if self.descending else "")


def predicate(value: object) -> Predicate:
    if not isinstance(value, Predicate):
        raise TypeError(
            f"expected a condition on model properties, got {value!r}: "
            "compare a property read on the class, such as Person.born < 1970"
        )
    return value


def ordering(value: object) -> Ordering:
    if isinstance(value, Ordering):
        return value
    if isinstance(value, Property):
        return value.asc()
    raise TypeError(f"expected a property or its .desc(), got {value!r}")


def _logical(operator: str, predicates: tuple[Predicate | bool, ...]) -> Predicate:
    if not predicates:
        raise ValueError(f"{operator.lower()}_() needs at least one condition")
    return Logical(operator, tuple(predicate(item) for item in predicates))


def and_(*predicates: Predicate | bool) -> Predicate:
    """All the conditions hold."""
    return _logical("AND", predicates)


def or_(*predicates: Predicate | bool) -> Predicate:
    """At least one of the conditions holds."""
    return _logical("OR", predicates)


def not_(condition: Predicate | bool) -> Predicate:
    """The condition does not hold."""
    return Not(predicate(condition))


def col(value: T) -> Property[T]:
    """Type a property read on the class as the expression it is at runtime."""
    if not isinstance(value, Property):
        raise TypeError(f"{value!r} is not a property read on a model class")
    return value


def asc(value: Any) -> Ordering:
    """Sort by this property, in ascending order."""
    return col(value).asc()


def desc(value: Any) -> Ordering:
    """Sort by this property, in descending order."""
    return col(value).desc()
