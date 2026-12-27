from collections.abc import Mapping
from functools import cache
from typing import Any

from neo4j import Record
from neo4j.graph import Node as Neo4jNode
from neo4j.graph import Relationship as Neo4jRelationship
from pydantic import BaseModel, TypeAdapter

from ._errors import CypherModelError
from ._model import (
    GraphModel,
    Node,
    Relationship,
    endpoint,
    most_precise,
    nullable_properties,
)
from ._values import from_graph, is_union, to_whenever, unwrap, with_whenever


@cache
def _adapter(target: Any) -> TypeAdapter[Any]:
    return TypeAdapter(target)


def hydrate(target: Any, value: Any) -> Any:
    """A value read from the driver, validated as `target`."""
    if isinstance(value, Neo4jNode):
        if is_union(target):
            target = unwrap(target)
        if isinstance(target, type) and issubclass(target, Node):
            target = most_precise(target, value.labels)
    if isinstance(target, type) and issubclass(target, BaseModel):
        if value is None:
            raise CypherModelError(
                f"a column read as {target.__name__} is null: "
                f"use returns={target.__name__} | None for an OPTIONAL MATCH"
            )
        if issubclass(target, Relationship) and isinstance(value, Neo4jRelationship):
            ends = (value.start_node, value.end_node)
            if any(end is None or not end.labels for end in ends):
                raise CypherModelError(
                    f"a {target.__name__} is read with its source and target: "
                    "return them in the same row, as in RETURN s, r, t"
                )
            data = from_graph(value)
            data["source"] = hydrate(endpoint(target, "source"), value.start_node)
            data["target"] = hydrate(endpoint(target, "target"), value.end_node)
            return _validate(target, data)
        data = from_graph(value)
        if not isinstance(data, dict):
            raise TypeError(
                f"cannot read a {target.__name__} from {type(value).__name__} {value!r}"
            )
        return _validate(target, data)
    return _adapter(target).validate_python(to_whenever(target, from_graph(value)))


def _validate(target: type[BaseModel], data: dict[str, Any]) -> Any:
    data = with_whenever(target, data)
    if issubclass(target, GraphModel):
        # SET n += {p: null} removes p, so an absent property reads as None
        for prop in nullable_properties(target):
            data.setdefault(prop, None)
    return target.model_validate(data)


def _is_row(value: Any) -> bool:
    return isinstance(value, Mapping | Neo4jNode | Neo4jRelationship)


def read_row(record: Record, returns: Any) -> Any:
    """A record as the `returns=` of `Session.cypher()` asks."""
    if returns is None:
        return {key: from_graph(record[key]) for key in record.keys()}  # noqa: SIM118
    if isinstance(returns, tuple):
        if len(record) != len(returns):
            raise ValueError(
                f"returns= names {len(returns)} types but the query returns "
                f"{len(record)} columns: {', '.join(record.keys())}"
            )
        return tuple(hydrate(item, record[i]) for i, item in enumerate(returns))
    if len(record) == 1 and not (
        isinstance(returns, type)
        and issubclass(returns, BaseModel)
        and not (_is_row(record[0]) or record[0] is None)
    ):
        return hydrate(returns, record[0])
    if isinstance(returns, type) and issubclass(returns, BaseModel):
        return hydrate(returns, dict(zip(record.keys(), record, strict=True)))
    raise ValueError(
        f"returns={returns!r} reads one column but the query returns "
        f"{len(record)}: {', '.join(record.keys())}"
    )
