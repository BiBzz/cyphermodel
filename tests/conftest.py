import os
from collections.abc import AsyncIterator

import pytest

from cyphermodel import Graph

# CYPHERMODEL_TEST_DATABASES="neo4j=bolt://localhost:7687,memgraph=bolt://localhost:7688"
DATABASES = dict(
    item.split("=", 1)
    for item in os.environ.get("CYPHERMODEL_TEST_DATABASES", "").split(",")
    if item
)


@pytest.fixture(params=sorted(DATABASES) or ["none"])
async def graph(request: pytest.FixtureRequest) -> AsyncIterator[Graph]:
    if not DATABASES:
        pytest.skip("CYPHERMODEL_TEST_DATABASES names no database")
    async with Graph(DATABASES[request.param]) as graph:
        async with graph.session() as session:
            await session.cypher("MATCH (n) DETACH DELETE n", write=True)
        yield graph
