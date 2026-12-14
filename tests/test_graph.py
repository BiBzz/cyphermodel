from datetime import UTC, date, datetime, timedelta
from typing import LiteralString
from zoneinfo import ZoneInfo

import pytest
from neo4j import AsyncGraphDatabase
from neo4j.exceptions import Neo4jError
from pydantic import BaseModel
from whenever import Date, Instant, PlainDateTime, ZonedDateTime

from cyphermodel import (
    CypherModelError,
    Dialect,
    Field,
    Graph,
    MissingEndpointError,
    Node,
    Relationship,
    col,
    desc,
    or_,
    select,
)

from .conftest import DATABASES
from .models import ActsIn, Directs, Event, Genre, Movie, Person

KEANU = Person(name="Keanu Reeves", born=1964)
CARRIE = Person(name="Carrie-Anne Moss", born=1967)
LANA = Person(name="Lana Wachowski", born=1965)
MATRIX = Movie(title="The Matrix", released=1999, tagline="Welcome to the Real World")
RELOADED = Movie(title="The Matrix Reloaded", released=2003)


async def count(
    graph: Graph, query: LiteralString = "MATCH (n) RETURN count(n)"
) -> int:
    async with graph.session() as session:
        return (await session.cypher(query, returns=int)).one()


async def seed(graph: Graph) -> None:
    async with graph.session() as session:
        session.add_all([KEANU, CARRIE, LANA, MATRIX, RELOADED])
        session.add_all(
            [
                ActsIn(source=KEANU, target=MATRIX, roles=["Neo"]),
                ActsIn(source=CARRIE, target=MATRIX, roles=["Trinity"]),
                ActsIn(source=KEANU, target=RELOADED, roles=["Neo"]),
                Directs(source=LANA, target=MATRIX),
            ]
        )
        await session.commit()


async def test_commit_merges_by_primary_key(graph: Graph) -> None:
    await seed(graph)
    await seed(graph)
    assert await count(graph) == 5
    assert await count(graph, "MATCH ()-[r]->() RETURN count(r)") == 4
    async with graph.session() as session:
        assert await session.get(Person, "Keanu Reeves") == KEANU
        assert await session.get(Person, "Nobody") is None


async def test_commit_updates_and_none_removes_a_property(graph: Graph) -> None:
    await seed(graph)
    async with graph.session() as session:
        session.add(Movie(title="The Matrix", released=1999))
        await session.commit()
        rows = await session.cypher(
            "MATCH (m:Movie {title: 'The Matrix'}) RETURN keys(m) AS keys"
        )
        assert sorted(rows.one()["keys"]) == ["released", "title"]


async def test_unstored_fields_are_not_written(graph: Graph) -> None:
    async with graph.session() as session:
        session.add(Person(name="Keanu Reeves", nickname="Neo"))
        await session.commit()
        rows = await session.cypher("MATCH (p:Person) RETURN keys(p) AS keys")
        assert "nickname" not in rows.one()["keys"]


async def test_missing_endpoint_rolls_the_commit_back(graph: Graph) -> None:
    async with graph.session() as session:
        session.add(KEANU)
        session.add(ActsIn(source=KEANU, target=MATRIX))
        with pytest.raises(MissingEndpointError, match="1 of 1 ActsIn"):
            await session.commit()
    assert await count(graph) == 0


async def test_delete_nodes_and_relationships(graph: Graph) -> None:
    await seed(graph)
    async with graph.session() as session:
        session.delete(ActsIn(source=KEANU, target=RELOADED))
        session.delete(CARRIE)
        await session.commit()
    assert await count(graph) == 4
    assert await count(graph, "MATCH ()-[r]->() RETURN count(r)") == 2


async def test_last_change_wins_and_rollback_forgets(graph: Graph) -> None:
    async with graph.session() as session:
        session.add(Person(name="Keanu Reeves", born=1900))
        session.add(KEANU)
        session.add(CARRIE)
        session.delete(CARRIE)
        session.add(LANA)
        session.rollback()
        session.add(KEANU)
        await session.commit()
        assert (await session.exec(select(Person))).all() == [KEANU]


async def test_batches_are_split(graph: Graph) -> None:
    people = [Person(name=f"Person {i}", born=1900 + i) for i in range(7)]
    small = Graph(graph.driver, batch_size=2)
    async with small, small.session() as session:
        session.add_all(people)
        session.add_all(ActsIn(source=p, target=MATRIX) for p in people)
        session.add(MATRIX)
        await session.commit()
    assert await count(graph, "MATCH (:Person)-[r:ACTS_IN]->() RETURN count(r)") == 7
    async with graph.session() as session:
        # a graph built on a driver leaves it open
        assert len(await session.exec(select(Person))) == 7


async def test_select(graph: Graph) -> None:
    await seed(graph)
    async with graph.session() as session:
        older = await session.exec(
            select(Person).where(col(Person.born) < 1966).order_by(desc(Person.born))
        )
        assert older.all() == [LANA, KEANU]
        page = await session.exec(
            select(Person).order_by(Person.name).offset(1).limit(1)
        )
        assert page.one() == KEANU
        found = await session.exec(
            select(Movie).where(
                or_(col(Movie.title).ends_with("Reloaded"), Movie.tagline == None),  # noqa: E711
                col(Movie.released).in_([2003, 2021]),
            )
        )
        assert found.all() == [RELOADED]


async def test_cypher_returns(graph: Graph) -> None:
    await seed(graph)

    class Credit(BaseModel):
        actor: str
        movies: int

    async with graph.session() as session:
        rows = await session.cypher(
            "MATCH (p:Person {name: $name}) RETURN p.name AS name, p.born AS born",
            {"name": "Keanu Reeves"},
        )
        assert rows.all() == [{"name": "Keanu Reeves", "born": 1964}]
        people = await session.cypher(
            "MATCH (p:Person)-[:DIRECTS]->(:Movie) RETURN p", returns=Person
        )
        assert people.all() == [LANA]
        edges = await session.cypher(
            "MATCH (p:Person)-[r:ACTS_IN]->(m:Movie {title: 'The Matrix Reloaded'}) "
            "RETURN p, r, m",
            returns=(Person, ActsIn, Movie),
        )
        person, acts_in, movie = edges.one()
        assert acts_in == ActsIn(source=KEANU, target=RELOADED, roles=["Neo"])
        assert (person, movie) == (KEANU, RELOADED)
        credits = await session.cypher(
            "MATCH (p:Person)-[:ACTS_IN]->(m) "
            "RETURN p.name AS actor, count(m) AS movies ORDER BY actor",
            returns=Credit,
        )
        assert credits.all() == [
            Credit(actor="Carrie-Anne Moss", movies=1),
            Credit(actor="Keanu Reeves", movies=2),
        ]
        projected = await session.cypher(
            "MATCH (m:Movie {title: 'The Matrix'}) RETURN m {.title, .released}",
            returns=Movie,
        )
        assert projected.one() == Movie(title="The Matrix", released=1999)
        with pytest.raises(ValueError, match="reads one column"):
            await session.cypher("RETURN 1 AS a, 2 AS b", returns=int)


async def test_read_transactions_refuse_writes(graph: Graph) -> None:
    async with graph.session() as session:
        with pytest.raises(Neo4jError):
            await session.cypher("CREATE (:Person {name: 'Intruder'})")
    assert await count(graph) == 0


async def test_dates(graph: Graph) -> None:
    paris = ZoneInfo("Europe/Paris")
    event = Event(
        code="launch",
        genre=Genre.SCIENCE_FICTION,
        at=datetime(2026, 12, 14, 21, 30, tzinfo=UTC),
        local=datetime(2026, 12, 14, 21, 30),
        day=date(2026, 12, 14),
        instant=Instant.from_utc(2026, 12, 14, 21, 30),
        zoned=ZonedDateTime(2026, 12, 14, 22, 30, tz="Europe/Paris"),
        plain=PlainDateTime(2026, 12, 14, 22, 30),
        calendar_day=Date(2026, 12, 14),
    )
    async with graph.session() as session:
        session.add(event)
        await session.commit()
        assert await session.get(Event, "launch") == event
        moment = await session.cypher(
            "MATCH (e:Event) RETURN e.zoned", returns=datetime
        )
        assert moment.one() == datetime(2026, 12, 14, 22, 30, tzinfo=paris)
        later = await session.cypher(
            "MATCH (e:Event) RETURN e.instant + $gap",
            {"gap": timedelta(hours=1)},
            returns=Instant,
        )
        assert later.one() == Instant.from_utc(2026, 12, 14, 22, 30)


async def test_naive_values_read_as_instants_are_utc(graph: Graph) -> None:
    async with graph.session() as session:
        await session.cypher(
            "CREATE (:Event {code: 'old', "
            "instant: localdatetime('2026-01-02T03:04:05')})",
            write=True,
        )
        event = await session.get(Event, "old")
        assert event is not None
        assert event.instant == Instant.from_utc(2026, 1, 2, 3, 4, 5)


async def test_create_all_is_idempotent_and_enforced(graph: Graph) -> None:
    first = await graph.create_all([Person, Movie])
    assert await graph.create_all([Person, Movie]) == first
    if await graph.dialect() is Dialect.MEMGRAPH:
        assert "CREATE INDEX ON :`Movie`(`released`)" in first
    async with graph.session() as session:
        session.add(KEANU)
        await session.commit()
        with pytest.raises(Neo4jError):
            await session.cypher("CREATE (:Person {name: 'Keanu Reeves'})", write=True)


@pytest.mark.skipif(
    not DATABASES, reason="CYPHERMODEL_TEST_DATABASES names no database"
)
async def test_dialects_are_detected() -> None:
    for name, url in DATABASES.items():
        driver = AsyncGraphDatabase.driver(url)
        try:
            dialect = await Graph(driver).dialect()
        finally:
            await driver.close()
        assert dialect is (Dialect.MEMGRAPH if "memgraph" in name else Dialect.NEO4J)


class Twin(Node):
    code: str = Field(primary_key=True)


class Links(Relationship[Twin, Twin]):
    pass


async def test_a_missing_endpoint_is_not_masked_by_duplicate_keys(graph: Graph) -> None:
    async with graph.session() as session:
        await session.cypher(
            "CREATE (:Twin {code: 'a'}), (:Twin {code: 'a'}), (:Twin {code: 'b'})",
            write=True,
        )
        a, b = Twin(code="a"), Twin(code="b")
        session.add(Links(source=a, target=b))
        session.add(Links(source=Twin(code="missing"), target=b))
        with pytest.raises(MissingEndpointError, match="1 of 2"):
            await session.commit()


async def test_a_relationship_to_a_deleted_node_fails(graph: Graph) -> None:
    await seed(graph)
    async with graph.session() as session:
        session.delete(LANA)
        session.add(ActsIn(source=LANA, target=RELOADED))
        with pytest.raises(MissingEndpointError):
            await session.commit()
    assert (
        await count(graph, "MATCH (:Person {name: 'Lana Wachowski'}) RETURN count(*)")
        == 1
    )


class Reading(Node):
    code: str = Field(primary_key=True)
    value: int | None


async def test_required_nullable_fields_read_back(graph: Graph) -> None:
    async with graph.session() as session:
        session.add(Reading(code="r", value=None))
        await session.commit()
        assert await session.get(Reading, "r") == Reading(code="r", value=None)


async def test_reads_explain_what_they_cannot_hydrate(graph: Graph) -> None:
    await seed(graph)
    async with graph.session() as session:
        with pytest.raises(CypherModelError, match="source and target"):
            await session.cypher(
                "MATCH ()-[r:ACTS_IN]->() RETURN r LIMIT 1", returns=ActsIn
            )
        query: LiteralString = "OPTIONAL MATCH (p:Person {name: 'Nobody'}) RETURN p"
        with pytest.raises(CypherModelError, match="Person | None"):
            await session.cypher(query, returns=Person)
        result = await session.cypher(query, returns=Person | None)
        assert result.all() == [None]
