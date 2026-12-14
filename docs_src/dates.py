from whenever import Instant

from cyphermodel import Field, Graph, Node


class Screening(Node):
    code: str = Field(primary_key=True)
    starts_at: Instant


async def schedule(graph: Graph) -> Screening | None:
    async with graph.session() as session:
        session.add(
            Screening(code="matrix-1", starts_at=Instant.from_utc(2026, 12, 14, 20))
        )
        await session.commit()
        return await session.get(Screening, "matrix-1")
