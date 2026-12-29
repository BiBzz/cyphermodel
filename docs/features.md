---
description: "The goals of CypherModel: async from end to end on the Neo4j driver, Pydantic nodes and relationships, strong typing, Cypher kept one step away."
---

# Features

## Designed for async Python

Web frameworks, task queues and data pipelines are async today, while most Python graph libraries still wrap a synchronous driver. A synchronous call inside an `async def` route blocks every other request of the process, so libraries end up telling you to write synchronous routes and let a thread pool absorb the waits.

CypherModel runs every query on the async Neo4j driver. A query is awaited like any other I/O, and a hundred concurrent requests need a hundred coroutines, not a hundred threads.

## Strongly typed, end to end

- Node and relationship models are typed classes.
- Query builders know which model they return: `select(Person)` yields `Person` objects.
- Raw Cypher declares what it returns, and the result is checked and built as those models.
- The package ships its type information and is checked with mypy in strict mode in CI.
- Raw Cypher must be a literal string: values travel as parameters, never inside the query.

## Pydantic models

A node is a Pydantic model: validation, serialization, aliases, computed fields and JSON Schema all keep working. In a FastAPI application, the model that reads a request body is the one written to the graph and the one returned in the response.

## Relationships as models

Graphs are about relationships. A relationship model declares its source and target node models and its own properties, and is created and deleted like a node. It is read with `cypher()`: `select()` and `get()` take node models only.

## Labels follow inheritance

A node model that inherits from another one carries both labels, so a base class groups several kinds of nodes:

```python
class Subject(Node):
    key: str = Field(primary_key=True)


class Substance(Subject):
    cas: str | None = None


class SubstanceFamily(Subject):
    pass


class Mentions(Relationship[Publication, Subject]):
    pass
```

A `Substance` is written `:Substance:Subject`. `select(Subject)` returns substances and families, each as its own class, and `Mentions` accepts both. The primary key of `Subject` is shared by all its subclasses.

To share fields without sharing a label, put them in a `GraphModel` and list it before `Node`:

```python
class Keyed(GraphModel):
    key: str = Field(primary_key=True)


class Publication(Keyed, Node):
    pass


class Author(Keyed, Node):
    pass
```

A `Publication` is written `:Publication` only, and a publication and an author may have the same key.

## Cypher, one step away

CypherModel does not try to replace Cypher. The query builder covers the everyday reads on one model: filters, ordering and pagination. Anything else, traversals included, is written in Cypher, with parameters, and still returns typed models. Traversals in the builder are on the [roadmap](design.md).

## Built for heavy writes

- Writes are grouped and sent with `UNWIND`, one query for many rows, in one transaction per commit.
- Managed transactions retry transient conflicts, and `commit()` also retries the race of two concurrent `MERGE` on the same key in Memgraph. `cypher(write=True)` does not retry that race.
- On Memgraph, a commit that writes a relationship conflicts with any concurrent write of its source node and is retried after a wait, which is slow when many tasks do it at once: write the relationships that leave one node in one commit.
- Coming next: writers that touch the same node will share a queue with a single writer, so that many concurrent tasks attaching edges to one node stop conflicting.

These patterns come from a production pipeline that links millions of scientific publications in Memgraph.

## Memgraph and Neo4j

Both databases speak Bolt and are reached through the same driver. CypherModel is tested against both, and names where they differ (constraints, indexes, procedures) instead of assuming one of them.
