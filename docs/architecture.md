---
description: "How CypherModel is built: class level expressions on Pydantic models, the unit of work, typed results, values in and out of Bolt, and the choices behind them."
---

# Architecture

This page records how CypherModel is built and why, for contributors. The [design page](design.md) states the goals and the roadmap.

## Modules

| Module | Role |
|---|---|
| `_fields.py` | `Field()`, a Pydantic field carrying a `GraphField` (primary key, unique, index, stored) in its metadata |
| `_model.py` | `GraphMeta`, `GraphModel`, `Node`, `Relationship[S, T]`: labels and their inheritance, types, primary keys, identifier checks |
| `_expression.py` | `Property`, predicates, orderings, and their compilation to Cypher with parameters |
| `_select.py` | `select()` and the immutable `Select` statement |
| `_graph.py` | `Graph` (driver, dialect, schema) and `Session` (unit of work, reads, raw Cypher) |
| `_values.py` | values sent to Bolt and read back, as whenever types |
| `_hydrate.py` | records read as the types `returns=` asks |
| `_result.py` | `Result`, the rows of a query |

## Properties read on the class

`Person.born < 1970` must build a query, while `Person(...).born` is an `int`. SQLModel gets this from SQLAlchemy descriptors. CypherModel has no descriptor: Pydantic removes field defaults from the class, so reading a field name on the class reaches the metaclass `__getattr__`, which returns a `Property`. Instances read their own `__dict__` and never get there.

- **The `_building` guard.** While Pydantic builds a model, it reads class attributes to find inherited defaults. If `__getattr__` answered then, a subclass would take a `Property` as a default. `GraphMeta.__new__` and `model_rebuild()` set a context variable that turns the lookup off. Since `__new__` adds a frame, it captures the namespace of the frame defining the class itself, so annotations naming local classes still resolve. Tests cover inheritance, forward references and local annotations, since this depends on how Pydantic builds models.
- **Hidden from type checkers.** `__getattr__` is defined under `if not TYPE_CHECKING`, as Pydantic does, so `Person.nmae` stays a type error.
- **Stored fields only.** Reading a field declared with `stored=False` on the class raises `AttributeError`, since the graph has nothing to compare it with.
- **The typing lie.** Like SQLModel, the checker sees `Person.born` as `int | None`, so `where()` accepts `bool` and `col()` turns a property back into a `Property[T]` for the checker, which `Optional` comparisons, `in_()` and `&`, `|`, `~` need. At runtime a plain `bool` in `where()` raises, and so does using an expression as a truth value, which catches `if Person.born == 1`.
- **`dataclass_transform`** on the metaclass, with our `Field` among the field specifiers, gives typed keyword arguments to models. `default` is keyword only, since checkers only see a default passed by name.

Rejected: descriptor typed fields (`born: Prop[int | None]`). They type soundly, but the annotations stop being plain Pydantic, which goes against "Pydantic is the model".

## Inherited labels

A node carries its own label and the labels of the node models its class inherits from: a `Substance(Subject)` is written `:Substance:Subject`. The type checker already takes a `Substance` where a `Subject` is expected, so the graph says the same.

- **The own label identifies.** Nodes are merged, deleted and matched as relationship ends on the label of their own class and its primary key; a `SET` then adds the inherited labels. `MERGE` on every label would create a second node when the existing one lacks an inherited label, as nodes written by 0.1.0 do. Such a node gets its inherited labels the next time it is written, and `select()` on the base does not find it before.
- **Reads take the most precise model.** `get()`, `exec()` and `cypher()` build a node read as a base with the subclass its labels name, relationship ends included. When two unrelated subclasses match, or when the subclass is not imported, the node is read as the model asked for. A subclass that reuses the label of its base (`__label__ = "Person"` on a `Person` subclass) is a view: it is read only when asked for. Nodes inside a collection (`returns=list[Subject]`) are read as the declared model.
- **Fields without a label.** Inheriting from a node model always brings its label. Fields shared by unrelated node models go in a `GraphModel` subclass, listed before `Node`: `class Publication(Keyed, Node)`. It is not a node, so it has no label, no constraint of its own, and `select()` refuses it.
- **A key declared on a base node model is shared.** `create_all()` constrains it on the label of the base, so two nodes of different subclasses cannot have the same key. Without that constraint, `get()` on the base raises `MultipleResultsFound` for a key found twice. To keep the keys apart, declare the key on each subclass, directly or through a `GraphModel`.

## Unit of work

`add()`, `add_all()` and `delete()` record operations keyed by model and primary key (by both ends for a relationship), so the last change to an object wins. `commit()` groups them by model and step, and runs one managed write transaction:

1. relationship deletes, then node deletes (`DETACH DELETE`), so that a relationship added to a node deleted in the same commit fails instead of vanishing;
2. node merges: `UNWIND $rows AS row MERGE (n:Label {key: row.key}) SET n:Inherited, n += row.properties`;
3. relationship merges, which `MATCH` both ends and count the input rows they wrote (`count(DISTINCT row)`, so duplicate keys cannot hide a missing row): a missing end raises `MissingEndpointError` and rolls everything back, instead of skipping the row silently. The source key is first set to itself: Memgraph lets two concurrent `MERGE` create the same relationship, and this write makes them conflict. Such a commit therefore conflicts on Memgraph with any concurrent write of the source node, a relationship in either direction or a property: the driver retries the one that loses after a wait that starts at one second and grows, for up to its `max_transaction_retry_time` (30 s by default), then `commit()` raises the driver's `TransientError`. Neo4j locks both nodes in `MERGE` by itself and does not get that write. Two commits that also create the source node are told apart by its unique constraint, which `create_all()` sets.

A relationship end is an instance of the declared node model or of a subclass. It is matched on the label and key of its own class, so relationships are also grouped by the classes of their ends. After a failed commit the pending work stays, for `commit()` again or `rollback()`.

Rows are split by `Graph(batch_size=...)`. `SET n += row.properties` with a `None` value removes the property, and leaves undeclared properties alone. A relationship is identified by its ends and type, so there is one per pair and type.

`SET n += {p: null}` removes `p`, so a required field that accepts `None` is read back as `None` when its property is absent. Properties are read from the attributes, not from `model_dump()`, so `exclude=True` and serializers only shape the API output.

Reads do not flush pending writes: a read sees what is committed. The driver retries transient errors. Memgraph also lets two concurrent `MERGE` create the same key, then fails one commit on the unique constraint; `commit()` retries that case up to `Graph(write_attempts=...)` times. The retry needs no delay, since the second attempt finds the node, so it is a loop rather than a dependency on `stamina`. A genuine violation of another unique property is retried too, then raised: a few wasted attempts, against parsing server messages.

## Reads and typed results

`exec()`, `get()` and `cypher()` read every record inside the transaction, then validate them, so a `Result` is a plain list with `all()`, `first()`, `one()` and `one_or_none()`. `count()` runs the conditions of a `select()` without its ordering, offset and limit, so the statement of a page also gives its total. `cypher()` is overloaded on `returns=`: nothing gives dicts, one type gives that type, a tuple of up to four types gives tuples. Node and relationship values, map projections and Pydantic models read from several columns are validated by the model; other types by a cached `TypeAdapter`. A relationship is read with its two ends, which the query must return too; otherwise the read fails with a message that says so. A null column read as a model asks for `returns=Model | None`.

`cypher()` takes a `LiteralString`, as the driver does, so a query built from user input is an error for the type checkers that check `LiteralString`, such as pyright; mypy does not. Labels, types and property names are checked as plain identifiers when a model is defined, and again by `quote()` where any name enters Cypher, so a hand built `Property` cannot inject backticks; every value is a parameter.

## Values in and out

- Out: enums as their value, UUID and Decimal as strings, whenever types as the driver's own temporal types, which keep nanoseconds, other types (URLs, IP addresses, paths) as Pydantic serializes them to JSON. Decimal is text in the graph, so it compares and sorts as text: store money as integer cents.
- Refused: maps and lists of maps (a nested model, a `dict` field), which Memgraph stores and Neo4j rejects, so both refuse them at commit; and secrets (`SecretStr`), which would be written as their mask.
- Zoned datetimes are sent with a pytz zone. The driver passes its own `DateTime` to `tzinfo.utcoffset()`, and `ZoneInfo.utcoffset()` misreads that object: wrong offsets, or a crash of the interpreter, with every driver version tested (5.28 to 6.4). pytz is already a dependency of the driver.
- In: driver temporal types become whenever types: a datetime without a zone a `PlainDateTime`, one with an offset an `OffsetDateTime`, one with a named zone a `ZonedDateTime`. A field declared as an `Instant` takes the three, the first as UTC.
- That conversion to `Instant` covers top-level fields, optional or not, not the items of a list.
- The standard `datetime` types are refused, in models and as values, so that one library decides what a zone means. A duration with months and a time with an offset have no whenever type: they stay `neo4j.time` types.

## Schema

`Graph.create_all()` reads the dialect from the server agent once. Neo4j gets named `IF NOT EXISTS` constraints and indexes. Memgraph gets a unique constraint and an index per unique property, since its constraints do not speed up lookups, and both statements are idempotent there. Each statement runs in its own auto-commit transaction, which Memgraph requires for index creation.

## Dependencies

Runtime dependencies are `neo4j`, `pydantic`, `whenever` and `pytz` (already required by the driver, declared because CypherModel imports it), with lower bounds only: a library must not pin what the application installs. The two-week rule applies through `exclude-newer` in `[tool.uv]`, and development tools are pinned exactly. CI runs the tests on Python 3.11 to 3.14 against Neo4j 5.26, Neo4j 2026.10 and Memgraph 3.14, and once with the oldest declared versions.

There is no settings object: a library takes its configuration as arguments (`Graph(url, auth=..., database=..., batch_size=..., write_attempts=...)`), and the application reads them from its own settings.
