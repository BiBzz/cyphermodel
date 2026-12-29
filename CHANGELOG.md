# Changelog

Notable changes to this project, newest first.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-29

### Added

- `session.count(statement)`: how many nodes a `select()` keeps, whatever its
  offset and limit, for the total of a page.
- `iequals()`, `icontains()`, `istarts_with()` and `iends_with()` on a property
  ignore case.

### Changed

- **Breaking:** dates and times are whenever types only. Values read with
  `cypher()` are whenever types, a field declared as a `datetime` type raises
  `ModelDefinitionError`, and a `datetime` value sent to the graph raises
  `TypeError`. A duration with months and a time with an offset, which whenever
  does not have, are still read as `neo4j.time` types.
- **Breaking:** whenever is a dependency, and the `whenever` extra is gone.
- Datetimes, times and durations keep their nanoseconds.

### Fixed

- Concurrent commits of the same relationship created it several times on
  Memgraph. A commit that writes a relationship now conflicts there with any
  concurrent write of its source node, and the driver retries the one that loses.
- A `neo4j.time.Duration` was sent to the graph as a list.

## [0.2.0] - 2026-12-27

### Added

- `select()`, `get()` and `cypher()` read a node asked for as a base model with
  the most precise subclass its labels name.
- A relationship declared on a base model accepts its subclasses.
- Documented: a `GraphModel` subclass shares fields between node models without
  sharing a label, as in `class Publication(Keyed, Node)`.

### Changed

- **Breaking:** a node is also written with the labels of the node models its
  class inherits from: with `class Actor(Person)`, an `Actor` is now
  `:Actor:Person`, is found by `select(Person)`, and shares the primary key
  constraint of `Person`. To share fields only, move them to a `GraphModel`.
  Nodes written by 0.1.0 get these labels when they are written again.
- `returns=Model | None` reads an absent property as `None` when its field is
  required and accepts `None`, as `returns=Model` does.

## [0.1.0] - 2026-12-14

First version published on PyPI.

### Added

- `Node` and `Relationship[Source, Target]`, Pydantic models mapped to labels
  and relationship types; `Field()` declares the primary key, unique and
  indexed properties, and fields kept out of the graph.
- `Graph`, on the async Neo4j driver, for Neo4j and Memgraph, and its
  `session()`: `add()`, `add_all()` and `delete()` gathered and written by
  `commit()` in one transaction, batched with `UNWIND` and merged on primary
  keys; `get()` by primary key.
- `select(Model)` with `where()`, `order_by()`, `offset()` and `limit()`,
  compiled to parameterized Cypher, and typed results.
- `session.cypher()`: raw Cypher with parameters, read as dicts, as one type,
  or as a tuple of types; read transactions unless `write=True`.
- `Graph.create_all()`: constraints and indexes from the models, in the
  syntax of each database.
- Dates: stdlib types, and the `whenever` types when it is installed
  (`cyphermodel[whenever]`).

[Unreleased]: https://gitlab.com/businessagile/libraries/cyphermodel/-/compare/v0.3.0...development
[0.3.0]: https://gitlab.com/businessagile/libraries/cyphermodel/-/compare/v0.2.0...v0.3.0
[0.2.0]: https://gitlab.com/businessagile/libraries/cyphermodel/-/compare/v0.1.0...v0.2.0
[0.1.0]: https://gitlab.com/businessagile/libraries/cyphermodel/-/tags/v0.1.0
