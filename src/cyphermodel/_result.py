from collections.abc import Iterator
from typing import Generic, TypeVar

from ._errors import MultipleResultsFound, NoResultFound

T = TypeVar("T")


class Result(Generic[T]):
    """The rows of a query, read in full inside its transaction."""

    __slots__ = ("_rows",)

    def __init__(self, rows: list[T]) -> None:
        self._rows = rows

    def __iter__(self) -> Iterator[T]:
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def __repr__(self) -> str:
        return f"Result({self._rows!r})"

    def all(self) -> list[T]:
        """Every row, as a new list."""
        return list(self._rows)

    def first(self) -> T | None:
        """The first row, or None when there is none."""
        return self._rows[0] if self._rows else None

    def one_or_none(self) -> T | None:
        """The only row, or None; raises `MultipleResultsFound` if there are more."""
        if len(self._rows) > 1:
            raise MultipleResultsFound(f"expected at most one row, got {len(self)}")
        return self.first()

    def one(self) -> T:
        """The only row; raises `NoResultFound` or `MultipleResultsFound` otherwise."""
        if not self._rows:
            raise NoResultFound("expected one row, got none")
        if len(self._rows) > 1:
            raise MultipleResultsFound(f"expected one row, got {len(self)}")
        return self._rows[0]
