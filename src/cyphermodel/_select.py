from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Generic, Self, TypeVar

from ._expression import Context, Ordering, Predicate, ordering, predicate, quote
from ._model import Node

N = TypeVar("N", bound=Node)


@dataclass(frozen=True, slots=True)
class Select(Generic[N]):
    """A query on the nodes of one model; each method returns a new statement."""

    model: type[N]
    predicates: tuple[Predicate, ...] = ()
    orderings: tuple[Ordering, ...] = ()
    skip: int | None = None
    count: int | None = None

    def where(self, *conditions: Predicate | bool) -> Self:
        """Keep the nodes for which every condition holds."""
        return replace(
            self, predicates=self.predicates + tuple(map(predicate, conditions))
        )

    def order_by(self, *keys: Any) -> Self:
        """Sort by properties: `Person.born`, or `desc(Person.born)`."""
        return replace(self, orderings=self.orderings + tuple(map(ordering, keys)))

    def offset(self, skip: int) -> Self:
        """Skip the first rows."""
        return replace(self, skip=_count(skip))

    def limit(self, count: int) -> Self:
        """Return at most this many rows."""
        return replace(self, count=_count(count))

    def compile(self) -> tuple[str, dict[str, Any]]:
        """The Cypher query of this statement and its parameters."""
        context = Context({self.model: "n"})
        lines = [*self._match(context), "RETURN n"]
        if self.orderings:
            keys = ", ".join(o.cypher(context) for o in self.orderings)
            lines.append(f"ORDER BY {keys}")
        if self.skip is not None:
            lines.append(f"SKIP {context.parameter(self.skip)}")
        if self.count is not None:
            lines.append(f"LIMIT {context.parameter(self.count)}")
        return "\n".join(lines), context.parameters

    def compile_count(self) -> tuple[str, dict[str, Any]]:
        """The Cypher query counting the nodes `where()` keeps, and its parameters."""
        context = Context({self.model: "n"})
        lines = [*self._match(context), "RETURN count(n) AS total"]
        return "\n".join(lines), context.parameters

    def _match(self, context: Context) -> list[str]:
        lines = [f"MATCH (n:{quote(self.model.__label__)})"]
        if self.predicates:
            conditions = " AND ".join(p.cypher(context) for p in self.predicates)
            lines.append(f"WHERE {conditions}")
        return lines


def _count(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"expected a non negative integer, got {value!r}")
    return value


def select(model: type[N], /) -> Select[N]:
    """Start a query on the nodes of a model: `select(Person).where(...)`."""
    if not (isinstance(model, type) and issubclass(model, Node)):
        raise TypeError(f"select() takes a node model, got {model!r}")
    return Select(model)
