from cyphermodel import Graph

from .models import Movie, Person


async def prepare(graph: Graph) -> None:
    await graph.create_all([Person, Movie])
