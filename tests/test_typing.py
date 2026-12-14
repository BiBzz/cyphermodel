from typing import Any, assert_type

from cyphermodel import (
    Field,
    Node,
    Property,
    Relationship,
    Result,
    Session,
    col,
    select,
)
from cyphermodel._select import Select


class Person(Node):
    name: str = Field(primary_key=True)
    born: int | None = None


class Movie(Node):
    title: str = Field(primary_key=True)
    released: int


class ActsIn(Relationship[Person, Movie]):
    roles: list[str] = []


def test_models_take_typed_keyword_arguments() -> None:
    keanu = Person(name="Keanu Reeves")
    assert_type(keanu.born, int | None)
    edge = ActsIn(source=keanu, target=Movie(title="The Matrix", released=1999))
    assert_type(edge.source, Person)
    assert_type(edge.target, Movie)


def test_class_properties_are_expressions_for_the_checker() -> None:
    assert_type(select(Person), Select[Person])
    assert_type(col(Person.born), Property[int | None])
    assert_type(select(Person).where(Person.name == "Keanu Reeves"), Select[Person])


async def check_results(session: Session) -> None:
    assert_type(await session.exec(select(Person)), Result[Person])
    assert_type(await session.get(Movie, "The Matrix"), Movie | None)
    assert_type(await session.cypher("RETURN 1"), Result[dict[str, Any]])
    assert_type(await session.cypher("RETURN 1", returns=int), Result[int])
    pairs = await session.cypher("RETURN 1, 2", returns=(Person, Movie))
    assert_type(pairs, Result[tuple[Person, Movie]])
    assert_type(pairs.all(), list[tuple[Person, Movie]])
