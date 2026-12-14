from cyphermodel import Graph, col, desc, select

from .models import Movie, Person


async def born_before(graph: Graph, year: int) -> list[Person]:
    async with graph.session() as session:
        statement = (
            select(Person)
            .where(col(Person.born) < year)
            .order_by(desc(Person.born))
            .limit(10)
        )
        people = await session.exec(statement)
        return people.all()


async def find_movie(graph: Graph, title: str) -> Movie | None:
    async with graph.session() as session:
        return await session.get(Movie, title)
