from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Generic, TypeVar
from uuid import UUID

import pytest
from pydantic import BaseModel, HttpUrl, SecretStr
from whenever import Instant, ZonedDateTime

from cyphermodel import (
    Field,
    ModelDefinitionError,
    MultipleResultsFound,
    Node,
    NoResultFound,
    Property,
    Relationship,
    Result,
    and_,
    col,
    desc,
    not_,
    or_,
    select,
)
from cyphermodel._model import (
    check_endpoints,
    graph_properties,
    key_of,
    most_precise,
)
from cyphermodel._values import from_graph, to_graph

from .models import (
    ActsIn,
    Event,
    Genre,
    Keyed,
    Movie,
    Person,
    Publication,
    Subject,
    Substance,
    SubstanceFamily,
)


class Actor(Person):
    pass


class Human(Node):
    __label__ = "Homo"
    name: str = Field(primary_key=True)


class PlaysIn(Relationship[Person, Movie]):
    __type__ = "ACTS_IN"


class HTTPLinksTo(Relationship[Movie, Movie]):
    pass


class Later(Node):
    code: str = Field(primary_key=True)
    next: Sooner | None = None


class Sooner(Node):
    code: str = Field(primary_key=True)
    born: int | None = 1


Later.model_rebuild()


def test_labels_and_types_default_to_class_names() -> None:
    assert Person.__label__ == "Person"
    assert Actor.__label__ == "Actor"
    assert Human.__label__ == "Homo"
    assert ActsIn.__type__ == "ACTS_IN"
    assert PlaysIn.__type__ == "ACTS_IN"
    assert HTTPLinksTo.__type__ == "HTTP_LINKS_TO"


def test_class_attributes_are_properties_and_instances_hold_values() -> None:
    born: object = Person.born
    assert isinstance(born, Property)
    assert repr(born) == "Person.born"
    assert Person(name="Keanu Reeves", born=1964).born == 1964
    with pytest.raises(AttributeError):
        _ = Person.missing  # type: ignore[attr-defined]


def test_subclasses_keep_their_defaults() -> None:
    assert Actor(name="Carrie-Anne Moss").born is None
    assert Sooner(code="a").born == 1
    assert Later(code="b", next=Sooner(code="c")).next == Sooner(code="c")


def test_pydantic_still_works() -> None:
    keanu = Person(name="Keanu Reeves", born=1964, nickname="Neo")
    assert keanu.model_dump() == {
        "name": "Keanu Reeves",
        "born": 1964,
        "nickname": "Neo",
    }
    assert Person.model_validate_json('{"name": "Keanu Reeves"}').born is None
    assert set(Person.model_json_schema()["properties"]) == {"name", "born", "nickname"}


def test_unstored_fields_and_relationship_ends_stay_out_of_the_graph() -> None:
    keanu = Person(name="Keanu Reeves", nickname="Neo")
    assert graph_properties(keanu) == {"name": "Keanu Reeves", "born": None}
    matrix = Movie(title="The Matrix", released=1999)
    edge = ActsIn(source=keanu, target=matrix, roles=["Neo"])
    assert graph_properties(edge) == {"roles": ["Neo"]}


def test_definition_errors() -> None:
    with pytest.raises(ModelDefinitionError, match="several primary keys"):

        class Twice(Node):
            a: str = Field(primary_key=True)
            b: str = Field(primary_key=True)

    with pytest.raises(ModelDefinitionError, match="plain identifier"):

        class Bad(Node):
            __label__ = "Bad Label"

    class Keyless(Node):
        value: int

    with pytest.raises(ModelDefinitionError, match="no primary key"):
        key_of(Keyless(value=1))


def test_relationship_ends_must_be_nodes() -> None:
    with pytest.raises(ModelDefinitionError, match="node model"):

        class Wrong(Relationship[Person, int]):  # type: ignore[type-var]
            pass


def test_expressions_have_no_truth_value() -> None:
    with pytest.raises(TypeError, match="no truth value"):
        bool(Person.born == 1964)
    with pytest.raises(TypeError, match="condition on model properties"):
        select(Person).where(True)


def test_select_compiles_to_parameterized_cypher() -> None:
    statement = (
        select(Person)
        .where(
            col(Person.born) < 1970,
            or_(col(Person.name).starts_with("K"), Person.name == "Laurence"),
            not_(col(Person.born).is_null()),
        )
        .order_by(desc(Person.born), Person.name)
        .offset(1)
        .limit(2)
    )
    query, parameters = statement.compile()
    assert query == (
        "MATCH (n:`Person`)\n"
        "WHERE n.`born` < $p0 AND (n.`name` STARTS WITH $p1 OR n.`name` = $p2) "
        "AND NOT n.`born` IS NULL\n"
        "RETURN n\n"
        "ORDER BY n.`born` DESC, n.`name`\n"
        "SKIP $p3\n"
        "LIMIT $p4"
    )
    assert parameters == {"p0": 1970, "p1": "K", "p2": "Laurence", "p3": 1, "p4": 2}


def test_select_operators() -> None:
    statement = select(Movie).where(
        (col(Movie.released) >= 1999) & ~(col(Movie.tagline) == None),  # noqa: E711
        and_(col(Movie.title).in_(["A", "B"]), col(Movie.title).contains("x")),
        Movie.tagline != None,  # noqa: E711
    )
    query, _ = statement.compile()
    assert "(n.`released` >= $p0 AND NOT n.`tagline` IS NULL)" in query
    assert "n.`title` IN $p1 AND n.`title` CONTAINS $p2" in query
    assert "n.`tagline` IS NOT NULL" in query


def test_select_refuses_other_models_and_bad_counts() -> None:
    with pytest.raises(ValueError, match="not part of this query"):
        select(Person).where(Movie.released > 1).compile()
    with pytest.raises(ValueError, match="non negative"):
        select(Person).limit(-1)
    assert "Actor" in select(Actor).where(col(Person.born) > 1).compile()[0]


def test_values_sent_to_the_graph() -> None:
    class Row(BaseModel):
        amount: Decimal

    assert to_graph(Genre.SCIENCE_FICTION) == "science fiction"
    assert to_graph(UUID(int=1)) == "00000000-0000-0000-0000-000000000001"
    assert to_graph({"rows": [Row(amount=Decimal("1.5"))]}) == {
        "rows": [{"amount": "1.5"}]
    }
    moment = to_graph(Instant.from_utc(2026, 12, 14))
    assert to_graph(moment) is moment
    assert graph_properties(Event(code="e", genre=Genre.DRAMA))["genre"] == "drama"


def test_result_accessors() -> None:
    assert Result([1, 2]).all() == [1, 2]
    assert Result([]).first() is None
    assert Result([3]).one() == 3
    with pytest.raises(NoResultFound):
        Result([]).one()
    with pytest.raises(MultipleResultsFound):
        Result([1, 2]).one_or_none()


def test_zoned_datetimes_are_sent_with_pytz_zones() -> None:
    moment = ZonedDateTime("2026-03-29T03:30:00.000000009[Europe/Paris]")
    for _ in range(20000):
        sent = to_graph(moment)
        assert sent.tzinfo.zone == "Europe/Paris"
        assert sent.utcoffset() == timedelta(hours=2)
        assert from_graph(sent) == moment


def test_names_are_checked_where_they_enter_cypher() -> None:
    with pytest.raises(ModelDefinitionError):
        select(Person).where(Property(Person, "a`b") == 1).compile()
    with pytest.raises(ValueError, match="at least one"):
        and_()


def test_field_rules() -> None:
    with pytest.raises(ModelDefinitionError, match="needs a default"):

        class Required(Node):
            code: str = Field(primary_key=True)
            cache: str = Field(stored=False)

    with pytest.raises(ModelDefinitionError, match="cannot be"):

        class Keyed(Node):
            code: str = Field(primary_key=True, stored=False, default="")

    with pytest.raises(ModelDefinitionError, match="one alias"):

        class Aliased(Node):
            code: str = Field(primary_key=True, serialization_alias="id")

    with pytest.raises(AttributeError, match="not stored"):
        _ = Person.nickname


class Wire(Node):
    key: str = Field(primary_key=True)
    source: str
    secret: str = Field(exclude=True)
    url: HttpUrl | None = None


def test_any_field_name_and_exclude_are_written() -> None:
    wire = Wire(key="w", source="s", secret="x", url=HttpUrl("https://example.com"))
    assert key_of(wire) == "w"
    assert graph_properties(wire) == {
        "key": "w",
        "source": "s",
        "secret": "x",
        "url": "https://example.com/",
    }


def test_values_the_graph_cannot_store_are_refused() -> None:
    class Inner(BaseModel):
        value: int

    class Nested(Node):
        code: str = Field(primary_key=True)
        inner: Inner | None = None
        password: SecretStr | None = None

    with pytest.raises(ModelDefinitionError, match="map"):
        graph_properties(Nested(code="n", inner=Inner(value=1)))
    with pytest.raises(TypeError, match="secret"):
        graph_properties(Nested(code="n", password=SecretStr("x")))


def test_datetime_is_refused() -> None:
    with pytest.raises(ModelDefinitionError, match=r"Meeting\.at is a datetime\.date"):

        class Meeting(Node):
            code: str = Field(primary_key=True)
            at: date | None = None

    for value in (datetime(2026, 1, 2), date(2026, 1, 2), time(3), timedelta(4)):
        with pytest.raises(TypeError, match="use the whenever types"):
            to_graph([value])


def test_local_annotations_resolve() -> None:
    class Local(BaseModel):
        value: int

    class Holder(Node):
        code: str = Field(primary_key=True)
        local: list[Local] = []

    assert Holder(code="h", local=[Local(value=1)]).local[0].value == 1


X = TypeVar("X")


class Tagged(Node, Generic[X]):
    code: str = Field(primary_key=True)
    tag: X


class IntTagged(Tagged[int]):
    pass


def test_generic_nodes() -> None:
    assert IntTagged.__label__ == "IntTagged"
    assert IntTagged(code="c", tag=1).tag == 1


def test_relationship_ends_accept_subclasses_only() -> None:
    check_endpoints(ActsIn(source=Actor(name="Keanu Reeves"), target=MATRIX_UNIT))
    edge = ActsIn(source=Person(name="Keanu Reeves"), target=MATRIX_UNIT)
    edge.source = MATRIX_UNIT  # type: ignore[assignment]
    with pytest.raises(TypeError, match="ActsIn.source is a Movie, not a Person"):
        check_endpoints(edge)


MATRIX_UNIT = Movie(title="The Matrix", released=1999)


class Drug(Substance):
    pass


class SubstanceView(Substance):
    __label__ = "Substance"


class SubstanceFood(Substance, SubstanceFamily):
    pass


class TaggedSubject(Subject, Generic[X]):
    tag: X


class IntTaggedSubject(TaggedSubject[int]):
    pass


def test_labels_are_inherited_from_labelled_bases() -> None:
    assert Subject.__inherited_labels__ == ()
    assert Substance.__inherited_labels__ == ("Subject",)
    assert Drug.__inherited_labels__ == ("Substance", "Subject")
    assert SubstanceFood.__inherited_labels__ == (
        "Substance",
        "SubstanceFamily",
        "Subject",
    )
    assert IntTaggedSubject.__inherited_labels__ == ("Subject",)


def test_a_graph_model_shares_fields_without_a_label() -> None:
    assert Publication.__label__ == "Publication"
    assert Publication.__inherited_labels__ == ()
    assert key_of(Publication(key="paper")) == "paper"
    query, _ = select(Publication).where(Keyed.key == "paper").compile()
    assert query == "MATCH (n:`Publication`)\nWHERE n.`key` = $p0\nRETURN n"


def test_the_most_precise_model_is_read() -> None:
    assert most_precise(Subject, {"Subject"}) is Subject
    assert most_precise(Subject, {"Subject", "Substance"}) is Substance
    assert most_precise(Subject, {"Subject", "Substance", "Drug"}) is Drug
    assert most_precise(Substance, {"Subject", "SubstanceFamily"}) is Substance
    # a view is read when it is asked for
    assert most_precise(SubstanceView, {"Subject", "Substance"}) is SubstanceView
    # two unrelated subclasses match, neither is more precise
    both = {"Subject", "Substance", "SubstanceFamily"}
    assert most_precise(Subject, both) is Subject
    assert most_precise(Subject, {*both, "SubstanceFood"}) is SubstanceFood
