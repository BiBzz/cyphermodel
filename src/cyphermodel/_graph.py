from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import TracebackType
from typing import Any, LiteralString, Self, TypeVar, cast, overload

from neo4j import AsyncDriver, AsyncGraphDatabase, AsyncManagedTransaction, Auth, Record
from neo4j import AsyncSession as Neo4jAsyncSession
from neo4j.exceptions import ClientError

from ._errors import CypherModelError, MissingEndpointError
from ._expression import quote
from ._fields import graph_field
from ._hydrate import hydrate, read_row
from ._model import (
    GraphModel,
    Node,
    Relationship,
    check_endpoints,
    graph_properties,
    key_of,
    node_models,
    primary_key,
)
from ._result import Result
from ._select import Select
from ._values import to_graph

logger = logging.getLogger("cyphermodel")

T = TypeVar("T")
T1 = TypeVar("T1")
T2 = TypeVar("T2")
T3 = TypeVar("T3")
T4 = TypeVar("T4")
N = TypeVar("N", bound=Node)

# deletes first, so that a relationship to a node deleted in the same commit fails
_RELATIONSHIP_DELETE, _NODE_DELETE, _NODE_MERGE, _RELATIONSHIP_MERGE = range(4)


class Dialect(StrEnum):
    """The database behind a Bolt URL."""

    NEO4J = "neo4j"
    MEMGRAPH = "memgraph"


def _trusted(query: str) -> LiteralString:
    # built from checked identifiers, with every value sent as a parameter
    trusted: LiteralString = cast(Any, query)
    return trusted


class Graph:
    """A graph database reached over Bolt, shared by the whole application.

    Pass a URL, or an `AsyncDriver` you already have. Other keyword arguments go to
    `AsyncGraphDatabase.driver()`.
    """

    def __init__(
        self,
        url_or_driver: str | AsyncDriver,
        *,
        auth: tuple[str, str] | Auth | None = None,
        database: str | None = None,
        batch_size: int = 1000,
        write_attempts: int = 3,
        **driver_options: Any,
    ) -> None:
        if batch_size < 1 or write_attempts < 1:
            raise ValueError("batch_size and write_attempts must be at least 1")
        if isinstance(url_or_driver, str):
            self.driver = AsyncGraphDatabase.driver(
                url_or_driver, auth=auth, **driver_options
            )
            self._owns_driver = True
        else:
            self.driver = url_or_driver
            self._owns_driver = False
        self.database = database
        self.batch_size = batch_size
        self.write_attempts = write_attempts
        self._dialect: Dialect | None = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the driver, if this graph created it."""
        if self._owns_driver:
            await self.driver.close()

    def session(self) -> Session:
        """A unit of work: `async with graph.session() as session: ...`."""
        return Session(self)

    async def dialect(self) -> Dialect:
        """Whether the server is Neo4j or Memgraph, read once from the server."""
        if self._dialect is None:
            info = await self.driver.get_server_info()
            agent = (info.agent or "").lower()
            self._dialect = Dialect.MEMGRAPH if "memgraph" in agent else Dialect.NEO4J
        return self._dialect

    async def create_all(self, models: Iterable[type[Node]] | None = None) -> list[str]:
        """Create the constraints and indexes the node models declare.

        Primary keys and `unique` fields get a unique constraint, `index` fields an
        index; on Memgraph, unique properties get an index too, since its
        constraints do not speed up lookups. Existing ones are left as they are.
        Without `models`, every node model defined so far is covered.
        """
        dialect = await self.dialect()
        statements = [
            statement
            for model in (node_models() if models is None else models)
            for statement in _schema(model, dialect)
        ]
        async with self.driver.session(database=self.database) as session:
            for statement in statements:
                logger.debug("schema: %s", statement)
                result = await session.run(_trusted(statement))
                await result.consume()
        return statements


def _schema(model: type[Node], dialect: Dialect) -> list[str]:
    label = model.__label__
    unique: list[str] = []
    indexed: list[str] = []
    for name, prop in model.__graph_properties__.items():
        options = graph_field(model.model_fields[name])
        if options.primary_key or options.unique:
            unique.append(prop)
        elif options.index:
            indexed.append(prop)
    if dialect is Dialect.MEMGRAPH:
        return [
            f"CREATE CONSTRAINT ON (n:{quote(label)}) ASSERT n.{quote(p)} IS UNIQUE"
            for p in unique
        ] + [f"CREATE INDEX ON :{quote(label)}({quote(p)})" for p in unique + indexed]
    return [
        f"CREATE CONSTRAINT {quote(f'{label}_{p}_unique')} IF NOT EXISTS "
        f"FOR (n:{quote(label)}) REQUIRE n.{quote(p)} IS UNIQUE"
        for p in unique
    ] + [
        f"CREATE INDEX {quote(f'{label}_{p}_index')} IF NOT EXISTS "
        f"FOR (n:{quote(label)}) ON (n.{quote(p)})"
        for p in indexed
    ]


def _is_unique_race(error: ClientError) -> bool:
    # Memgraph MERGE is not atomic: two writers can create the same key
    return "unique constraint violation" in (error.message or "").lower()


class Session:
    """A unit of work on a graph, opened with `async with graph.session()`.

    `add()` and `delete()` only record what to write; `commit()` writes it all in
    one transaction, batched with `UNWIND`. Reads run at once and do not see what
    is not committed yet.
    """

    def __init__(self, graph: Graph) -> None:
        self.graph = graph
        self._session: Neo4jAsyncSession | None = None
        self._pending: dict[tuple[Any, ...], tuple[int, GraphModel]] = {}

    async def __aenter__(self) -> Self:
        self._session = self.graph.driver.session(database=self.graph.database)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._pending.clear()
        if self._session is not None:
            await self._session.close()
            self._session = None

    @property
    def driver_session(self) -> Neo4jAsyncSession:
        """The driver session underneath, for what CypherModel does not cover."""
        if self._session is None:
            raise CypherModelError("use the session in `async with graph.session()`")
        return self._session

    def add(self, instance: GraphModel) -> None:
        """Write this node or relationship at the next `commit()`."""
        self._record(_NODE_MERGE, _RELATIONSHIP_MERGE, instance)

    def add_all(self, instances: Iterable[GraphModel]) -> None:
        """Write these nodes and relationships at the next `commit()`."""
        for instance in instances:
            self.add(instance)

    def delete(self, instance: GraphModel) -> None:
        """Delete this node, with its relationships, or this relationship."""
        self._record(_NODE_DELETE, _RELATIONSHIP_DELETE, instance)

    def _record(self, node_step: int, edge_step: int, instance: GraphModel) -> None:
        if isinstance(instance, Node):
            identity: tuple[Any, ...] = (type(instance), key_of(instance))
            self._pending[identity] = (node_step, instance)
        elif isinstance(instance, Relationship):
            check_endpoints(instance)
            identity = (
                type(instance),
                _ends(instance),
                key_of(instance.source),
                key_of(instance.target),
            )
            self._pending[identity] = (edge_step, instance)
        else:
            raise TypeError(f"expected a node or a relationship, got {instance!r}")

    def rollback(self) -> None:
        """Forget what was added or deleted since the last `commit()`."""
        self._pending.clear()

    async def commit(self) -> None:
        """Write what was added and deleted, in one transaction."""
        if not self._pending:
            return
        statements = _plan(self._pending.values(), await self.graph.dialect())
        batch = self.graph.batch_size

        async def work(tx: AsyncManagedTransaction) -> None:
            for query, rows, model in statements:
                for start in range(0, len(rows), batch):
                    chunk = rows[start : start + batch]
                    logger.debug("write %d rows: %s", len(chunk), query)
                    result = await tx.run(_trusted(query), rows=chunk)
                    if model is None:
                        await result.consume()
                        continue
                    record = await result.single(strict=True)
                    if record["written"] < len(chunk):
                        raise MissingEndpointError(
                            f"{len(chunk) - record['written']} of {len(chunk)} "
                            f"{model.__name__} relationships were not written: "
                            "their source or target node is not in the graph"
                        )

        for attempt in range(1, self.graph.write_attempts + 1):
            try:
                await self.driver_session.execute_write(work)
                break
            except ClientError as error:
                if attempt == self.graph.write_attempts or not _is_unique_race(error):
                    raise
                logger.info("retrying a write after a MERGE race: %s", error.message)
        self._pending.clear()

    async def _run(
        self, query: str, parameters: Mapping[str, Any], *, write: bool
    ) -> list[Record]:
        async def work(tx: AsyncManagedTransaction) -> list[Record]:
            result = await tx.run(_trusted(query), to_graph(parameters))
            return [record async for record in result]

        logger.debug("%s: %s", "write" if write else "read", query)
        session = self.driver_session
        if write:
            return await session.execute_write(work)
        return await session.execute_read(work)

    async def get(self, model: type[N], key: Any) -> N | None:
        """The node of this model with this primary key, or None."""
        query = (
            f"MATCH (n:{quote(model.__label__)} "
            f"{{{quote(primary_key(model)[1])}: $key}}) RETURN n"
        )
        records = await self._run(query, {"key": key}, write=False)
        rows = [hydrate(model, record["n"]) for record in records]
        return Result(rows).one_or_none()

    async def exec(self, statement: Select[N]) -> Result[N]:
        """Run a `select()` statement."""
        query, parameters = statement.compile()
        records = await self._run(query, parameters, write=False)
        return Result([hydrate(statement.model, record["n"]) for record in records])

    async def count(self, statement: Select[Any]) -> int:
        """How many nodes a `select()` keeps, whatever its offset and limit."""
        query, parameters = statement.compile_count()
        records = await self._run(query, parameters, write=False)
        total: int = records[0]["total"]
        return total

    @overload
    async def cypher(
        self,
        query: LiteralString,
        parameters: Mapping[str, Any] | None = None,
        *,
        returns: None = None,
        write: bool = False,
    ) -> Result[dict[str, Any]]: ...

    @overload
    async def cypher(
        self,
        query: LiteralString,
        parameters: Mapping[str, Any] | None = None,
        *,
        returns: type[T],
        write: bool = False,
    ) -> Result[T]: ...

    @overload
    async def cypher(
        self,
        query: LiteralString,
        parameters: Mapping[str, Any] | None = None,
        *,
        returns: tuple[type[T1], type[T2]],
        write: bool = False,
    ) -> Result[tuple[T1, T2]]: ...

    @overload
    async def cypher(
        self,
        query: LiteralString,
        parameters: Mapping[str, Any] | None = None,
        *,
        returns: tuple[type[T1], type[T2], type[T3]],
        write: bool = False,
    ) -> Result[tuple[T1, T2, T3]]: ...

    @overload
    async def cypher(
        self,
        query: LiteralString,
        parameters: Mapping[str, Any] | None = None,
        *,
        returns: tuple[type[T1], type[T2], type[T3], type[T4]],
        write: bool = False,
    ) -> Result[tuple[T1, T2, T3, T4]]: ...

    @overload
    async def cypher(
        self,
        query: LiteralString,
        parameters: Mapping[str, Any] | None = None,
        *,
        returns: object,
        write: bool = False,
    ) -> Result[Any]: ...

    async def cypher(
        self,
        query: LiteralString,
        parameters: Mapping[str, Any] | None = None,
        *,
        returns: Any = None,
        write: bool = False,
    ) -> Result[Any]:
        """Run Cypher with parameters and read its rows as the types in `returns`.

        Without `returns`, each row is a dict. With one type, each row is that
        type, read from the only column, or from the columns for a Pydantic model.
        With a tuple of types, each row is a tuple, one type per column. The query
        runs in a read transaction unless `write=True`.
        """
        records = await self._run(query, parameters or {}, write=write)
        return Result([read_row(record, returns) for record in records])


def _plan(
    pending: Iterable[tuple[int, GraphModel]], dialect: Dialect
) -> list[tuple[str, list[dict[str, Any]], type[GraphModel] | None]]:
    groups: dict[
        tuple[int, type[GraphModel], tuple[type[Node], ...]], list[dict[str, Any]]
    ] = {}
    for step, instance in pending:
        group = (step, type(instance), _ends(instance))
        groups.setdefault(group, []).append(_row(step, instance))
    return [
        (
            _statement(step, model, ends, dialect),
            rows,
            model if step == _RELATIONSHIP_MERGE else None,
        )
        for (step, model, ends), rows in sorted(
            groups.items(), key=lambda item: item[0][0]
        )
    ]


def _ends(instance: GraphModel) -> tuple[type[Node], ...]:
    if isinstance(instance, Relationship):
        return type(instance.source), type(instance.target)
    return ()


def _row(step: int, instance: GraphModel) -> dict[str, Any]:
    if isinstance(instance, Node):
        if step == _NODE_DELETE:
            return {"key": key_of(instance)}
        return {"key": key_of(instance), "properties": graph_properties(instance)}
    assert isinstance(instance, Relationship)
    row = {"source": key_of(instance.source), "target": key_of(instance.target)}
    if step == _RELATIONSHIP_MERGE:
        row["properties"] = graph_properties(instance)
    return row


def _statement(
    step: int, model: type[GraphModel], ends: tuple[type[Node], ...], dialect: Dialect
) -> str:
    if issubclass(model, Node):
        key = quote(primary_key(model)[1])
        node = f"(n:{quote(model.__label__)} {{{key}: row.key}})"
        if step == _NODE_MERGE:
            inherited = "".join(f":{quote(p)}" for p in model.__inherited_labels__)
            labels = f"n{inherited}, " if inherited else ""
            # merging on every label would duplicate a node that lacks one of them
            return f"UNWIND $rows AS row MERGE {node} SET {labels}n += row.properties"
        return f"UNWIND $rows AS row MATCH {node} DETACH DELETE n"
    assert issubclass(model, Relationship)
    source, target = ends
    source_key, target_key = (
        quote(primary_key(source)[1]),
        quote(primary_key(target)[1]),
    )
    source_node = f"(s:{quote(source.__label__)} {{{source_key}: row.source}})"
    target_node = f"(t:{quote(target.__label__)} {{{target_key}: row.target}})"
    edge = f"[r:{quote(model.__type__)}]"
    if step == _RELATIONSHIP_MERGE:
        # Memgraph lets two concurrent MERGE create the same relationship: writing
        # the source first makes them conflict, so the driver runs the loser again
        lock = (
            f"SET s.{source_key} = s.{source_key} "
            if dialect is Dialect.MEMGRAPH
            else ""
        )
        return (
            f"UNWIND $rows AS row MATCH {source_node} MATCH {target_node} {lock}"
            f"MERGE (s)-{edge}->(t) SET r += row.properties "
            "RETURN count(DISTINCT row) AS written"
        )
    return f"UNWIND $rows AS row MATCH {source_node}-{edge}->{target_node} DELETE r"
