---
description: "Design principles, scope and roadmap of CypherModel, the async and strongly typed Python library for graph databases."
---

# Design and roadmap

CypherModel is designed in the open. This page states what it aims at, what it leaves out, and in which order it is built. The reasons behind the implementation are in the [architecture notes](architecture.md). Discussion happens in the [GitHub issues](https://github.com/BiBzz/cyphermodel/issues).

## Principles

1. **Async only.** No synchronous twin of the API: one way to do each thing.
2. **Types first.** If the type checker cannot follow it, it is not the API.
3. **Pydantic is the model.** No parallel descriptor system to learn.
4. **Cypher is not hidden.** The builder covers common cases; raw Cypher is a first class citizen.
5. **Measure before optimizing.** Performance work, including native extensions, follows a measurement.

## Non goals

- Replacing Cypher with a complete Python query language.
- Schema migrations as a framework. Constraints and indexes are declared on models and applied explicitly.
- Supporting every graph database. Bolt databases first; others only through a clear engine interface.

## Roadmap

| Step | Content |
|---|---|
| 0.1 (released) | Connection and session, raw Cypher with typed results, node and relationship models, `MERGE` by primary key, batched writes, `select()` on one model with filters, ordering and pagination, constraints and indexes from models, Memgraph and Neo4j test matrix |
| 0.2 (released) | Labels inherited from base models, relationships and typed reads that follow them |
| 0.3 | Traversals in `select()`, several models per query, counting, pagination with [fastapi-object-pagination](https://fastapi-object-pagination.businessagile.eu) |
| 0.4 | Navigation between related nodes, relationship property indexes |
| 0.5 | Shared write queues for hot nodes, write metrics |
| 0.6 | FastAPI recipes, documentation tutorial |
| later | Embedded engines (LadybugDB), measured native acceleration |

## Prior art

CypherModel stands on what others built: [SQLModel](https://sqlmodel.tiangolo.com) for the shape of the API, [Neontology](https://github.com/ontolocy/neontology) for Pydantic first graph models and relationship classes, [neomodel](https://github.com/neo4j-contrib/neomodel) for a complete async object graph mapper (OGM) on Neo4j, [loomi](https://github.com/groc-prog/loomi) for Pydantic models on Neo4j and Memgraph, and the [Neo4j Python driver](https://neo4j.com/docs/api/python-driver/current/) underneath.
