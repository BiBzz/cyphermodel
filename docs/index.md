---
description: "CypherModel: Pydantic models for graph databases that speak Cypher (Memgraph, Neo4j), async from end to end and strongly typed."
---

<style>
.md-content .md-typeset h1 { display: none; }
</style>

# CypherModel

<p align="center">
  <a href="https://cyphermodel.businessagile.eu"><img src="img/logo.svg" alt="CypherModel" width="420"></a>
</p>
<p align="center">
    <em>CypherModel, graph databases in Python, fully async and strongly typed.</em>
</p>
<p align="center">
<a href="https://github.com/BiBzz/cyphermodel/blob/development/LICENSE" target="_blank"><img src="img/badges/license.svg" alt="License: MIT"></a>
<img src="img/badges/status.svg" alt="Status: alpha">
<img src="img/badges/python.svg" alt="Python 3.11+">
</p>

---

**Documentation**: <a href="https://cyphermodel.businessagile.eu" target="_blank">https://cyphermodel.businessagile.eu</a>

**Source Code**: <a href="https://github.com/BiBzz/cyphermodel" target="_blank">https://github.com/BiBzz/cyphermodel</a>

**Created by**: <a href="https://businessagile.eu/en/about" target="_blank">Alexandre BERREBI</a>, maintained by <a href="https://businessagile.eu" target="_blank">Business Agile</a>

---

CypherModel is a library for working with **graph databases** that speak **Cypher** (Memgraph, Neo4j) from Python code, with Python objects. It is **async from end to end**, **strongly typed**, and keeps Cypher one step away rather than hiding it.

**CypherModel** is based on Python type annotations, and powered by <a href="https://docs.pydantic.dev" target="_blank">Pydantic</a> and the async <a href="https://neo4j.com/docs/api/python-driver/current/" target="_blank">Neo4j Python driver</a>, which both Neo4j and Memgraph recommend.

The key features are:

* **Async only**: every call that reaches the database is awaited. No thread pool in disguise, no synchronous twin of the API.
* **Strongly typed**: nodes, relationships and query results are typed models. `select(Person)` returns `Person` objects, a misspelt property is a type error, and raw Cypher declares what it returns.
* **Pydantic models**: a node is a Pydantic model. The same class validates input, serializes output in your API, and maps to the graph.
* **Relationships are first class**: a relationship is a model with its own properties, its source and its target.
* **Labels follow inheritance**: with `class Actor(Person)`, an actor carries both labels, and `select(Person)` returns it as an `Actor`.
* **Cypher stays close**: a typed query builder covers the common reads, and raw Cypher with typed results covers the rest.
* **Built for load**: a session gathers what you add and writes it in one transaction, batched with `UNWIND` and merged on primary keys.
* **Neo4j and Memgraph**: tested against both, with the constraints and indexes each one needs.

## Graph databases in FastAPI

**CypherModel** is designed to fit **FastAPI** applications: the same models validate requests, document the OpenAPI schema and talk to the graph, and every route stays `async def`.

It follows the path opened by <a href="https://sqlmodel.tiangolo.com" target="_blank">SQLModel</a> for SQL databases: a thin layer on top of Pydantic and a solid driver.

## Requirements

A recent and currently supported <a href="https://www.python.org/downloads/" target="_blank">version of Python</a>, 3.11 or later.

A graph database reachable over Bolt: **Neo4j** 5 or later, or **Memgraph**.

## Installation

```console
$ pip install cyphermodel
---> 100%
Successfully installed cyphermodel neo4j pydantic whenever
```

Dates and times are <a href="https://whenever.readthedocs.io" target="_blank">whenever</a> types, installed with CypherModel.

## Example

For an introduction to graph databases and Cypher, see the <a href="https://memgraph.com/docs/querying" target="_blank">Memgraph</a> and <a href="https://neo4j.com/docs/cypher-manual/current/" target="_blank">Neo4j</a> guides.

### A small graph

Let's say we have people, movies, and who acts in what:

```cypher
(:Person {name: "Keanu Reeves", born: 1964})-[:ACTS_IN {roles: ["Neo"]}]->(:Movie {title: "The Matrix", released: 1999})
```

### Create the models

```python
from cyphermodel import Field, Node, Relationship


class Person(Node):
    name: str = Field(primary_key=True)
    born: int | None = None


class Movie(Node):
    title: str = Field(primary_key=True)
    released: int = Field(index=True)


class ActsIn(Relationship[Person, Movie]):
    roles: list[str] = []
```

The class `Person` is a **node model**, its label is `Person`. Each attribute is a property, and `name` identifies a person.

The class `ActsIn` is a **relationship model** from a `Person` to a `Movie`, its type is `ACTS_IN`. Its properties belong to the relationship itself.

### Connect and create the schema

```python
from cyphermodel import Graph

graph = Graph("bolt://localhost:7687", auth=("neo4j", "password"))


async def prepare() -> None:
    await graph.create_all([Person, Movie])
```

`create_all()` adds a unique constraint on each primary key and an index on `released`, in the syntax of the database it talks to.

### Write to the graph

```python
keanu = Person(name="Keanu Reeves", born=1964)
matrix = Movie(title="The Matrix", released=1999)


async def write() -> None:
    async with graph.session() as session:
        session.add_all(
            [
                keanu,
                matrix,
                ActsIn(source=keanu, target=matrix, roles=["Neo"]),
            ]
        )
        await session.commit()
```

The session gathers what you add and writes it in one transaction, with `MERGE` on the primary keys, batched with `UNWIND`. Writing the same objects again changes nothing. Adding a node whose key exists replaces every property its model declares, so a field left out goes back to its default, and `None` removes the property.

### Read from the graph

```python
from cyphermodel import col, desc, select


async def born_before(year: int) -> list[Person]:
    async with graph.session() as session:
        statement = (
            select(Person)
            .where(col(Person.born) < year)
            .order_by(desc(Person.born))
            .limit(10)
        )
        people = await session.exec(statement)
        return people.all()
```

`people.all()` is a `list[Person]`, and your editor knows it. `col()` tells the type checker that `Person.born` is a query expression here, which it needs for a property that may be `None`. `await session.get(Movie, "The Matrix")` reads one node by its primary key.

### Raw Cypher, still typed

When a query is better written in Cypher, write it in Cypher and keep the types:

```python
async def roles() -> list[tuple[Person, ActsIn, Movie]]:
    async with graph.session() as session:
        result = await session.cypher(
            "MATCH (p:Person)-[r:ACTS_IN]->(m:Movie) RETURN p, r, m",
            returns=(Person, ActsIn, Movie),
        )
        return result.all()
```

`returns=` takes one type or a tuple of types, one per column: node and relationship models, Pydantic models read from the columns, or any type Pydantic validates. Queries run in a read transaction unless you pass `write=True`, and the query must be a literal string, so values always travel as parameters.

### Editor support everywhere

Models are plain Pydantic models with type annotations, so autocompletion, inline errors and type checking work in models, in queries and on results, before anything reaches the database. The package is checked with mypy in strict mode.

## Pydantic and the Neo4j driver

**CypherModel** is a thin layer on two well maintained projects. A `Node` is a Pydantic model, so everything Pydantic does still works: validation, serialization, JSON Schema. Queries run on the async Neo4j driver, in managed read or write transactions, retried by the driver on transient errors.

## Author

Created by [Alexandre BERREBI](https://businessagile.eu/en/about), maintained by
[Business Agile](https://businessagile.eu).

## License

This project is licensed under the terms of the [MIT license](https://github.com/BiBzz/cyphermodel/blob/development/LICENSE).
