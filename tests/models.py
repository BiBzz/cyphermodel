from enum import StrEnum

from whenever import (
    Date,
    Instant,
    OffsetDateTime,
    PlainDateTime,
    Time,
    TimeDelta,
    ZonedDateTime,
)

from cyphermodel import Field, GraphModel, Node, Relationship


class Person(Node):
    name: str = Field(primary_key=True)
    born: int | None = None
    nickname: str | None = Field(default=None, stored=False)


class Movie(Node):
    title: str = Field(primary_key=True)
    released: int = Field(index=True)
    tagline: str | None = None


class ActsIn(Relationship[Person, Movie]):
    roles: list[str] = []


class Directs(Relationship[Person, Movie]):
    pass


class Genre(StrEnum):
    DRAMA = "drama"
    SCIENCE_FICTION = "science fiction"


class Event(Node):
    code: str = Field(primary_key=True)
    genre: Genre = Genre.DRAMA
    instant: Instant | None = None
    zoned: ZonedDateTime | None = None
    plain: PlainDateTime | None = None
    calendar_day: Date | None = None
    offset: OffsetDateTime | None = None
    doors: Time | None = None
    length: TimeDelta | None = None


class Keyed(GraphModel):
    key: str = Field(primary_key=True)


class Publication(Keyed, Node):
    pass


class Subject(Keyed, Node):
    name: str | None = None


class Substance(Subject):
    cas: str | None = None


class SubstanceFamily(Subject):
    members: int = 0


class Mentions(Relationship[Publication, Subject]):
    count: int = 1
