from cyphermodel import Graph

from .models import ActsIn, Movie, Person

keanu = Person(name="Keanu Reeves", born=1964)
carrie = Person(name="Carrie-Anne Moss", born=1967)
matrix = Movie(title="The Matrix", released=1999)


async def write(graph: Graph) -> None:
    async with graph.session() as session:
        session.add_all(
            [
                keanu,
                carrie,
                matrix,
                ActsIn(source=keanu, target=matrix, roles=["Neo"]),
                ActsIn(source=carrie, target=matrix, roles=["Trinity"]),
            ]
        )
        await session.commit()
