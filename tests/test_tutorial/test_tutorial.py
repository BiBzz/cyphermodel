from whenever import Instant

from cyphermodel import Graph
from docs_src import dates, raw_cypher, read, schema, write
from docs_src.models import ActsIn


async def test_tutorial(graph: Graph) -> None:
    await schema.prepare(graph)
    await write.write(graph)
    assert await read.born_before(graph, 1970) == [write.carrie, write.keanu]
    assert await read.find_movie(graph, "The Matrix") == write.matrix
    assert await raw_cypher.co_actors(graph, "Keanu Reeves") == [write.carrie]
    assert await raw_cypher.roles(graph) == [
        (
            write.carrie,
            ActsIn(source=write.carrie, target=write.matrix, roles=["Trinity"]),
            write.matrix,
        ),
        (
            write.keanu,
            ActsIn(source=write.keanu, target=write.matrix, roles=["Neo"]),
            write.matrix,
        ),
    ]
    assert await raw_cypher.casts(graph) == [
        raw_cypher.Cast(movie="The Matrix", actors=2)
    ]
    screening = await dates.schedule(graph)
    assert screening is not None
    assert screening.starts_at == Instant.from_utc(2026, 12, 14, 20)
