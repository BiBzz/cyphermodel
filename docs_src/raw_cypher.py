from pydantic import BaseModel

from cyphermodel import Graph

from .models import ActsIn, Movie, Person


class Cast(BaseModel):
    movie: str
    actors: int


async def co_actors(graph: Graph, name: str) -> list[Person]:
    async with graph.session() as session:
        result = await session.cypher(
            """
            MATCH (:Person {name: $name})-[:ACTS_IN]->(m:Movie),
                  (m)<-[:ACTS_IN]-(other:Person)
            RETURN DISTINCT other
            """,
            {"name": name},
            returns=Person,
        )
        return result.all()


async def roles(graph: Graph) -> list[tuple[Person, ActsIn, Movie]]:
    async with graph.session() as session:
        result = await session.cypher(
            "MATCH (p:Person)-[r:ACTS_IN]->(m:Movie) RETURN p, r, m ORDER BY p.name",
            returns=(Person, ActsIn, Movie),
        )
        return result.all()


async def casts(graph: Graph) -> list[Cast]:
    async with graph.session() as session:
        result = await session.cypher(
            """
            MATCH (m:Movie)<-[:ACTS_IN]-(p:Person)
            RETURN m.title AS movie, count(p) AS actors
            """,
            returns=Cast,
        )
        return result.all()
