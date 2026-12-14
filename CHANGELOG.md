# Changelog

Notable changes to this project, newest first.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://gitlab.com/businessagile/libraries/cyphermodel/-/compare/v0.1.0...development
[0.1.0]: https://gitlab.com/businessagile/libraries/cyphermodel/-/tags/v0.1.0
