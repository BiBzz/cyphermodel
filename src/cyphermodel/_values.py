from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from functools import cache
from sys import modules
from types import UnionType
from typing import Annotated, Any, Union, get_args, get_origin
from uuid import UUID
from zoneinfo import ZoneInfo

from neo4j.graph import Node as Neo4jNode
from neo4j.graph import Path as Neo4jPath
from neo4j.graph import Relationship as Neo4jRelationship
from neo4j.time import Date as Neo4jDate
from neo4j.time import DateTime as Neo4jDateTime
from neo4j.time import Duration as Neo4jDuration
from neo4j.time import Time as Neo4jTime
from pydantic import BaseModel, SecretBytes, SecretStr
from pydantic_core import to_jsonable_python
from pytz import FixedOffset
from pytz import timezone as pytz_timezone


def _is_whenever(value: object) -> bool:
    return type(value).__module__.partition(".")[0] == "whenever"


def to_graph(value: Any) -> Any:
    """A Python value as the Bolt driver can send it."""
    if isinstance(value, Enum):
        return to_graph(value.value)
    if value is None or isinstance(value, str | bool | int | float | bytes):
        return value
    if isinstance(value, UUID | Decimal):
        return str(value)
    if isinstance(value, BaseModel):
        return to_graph(value.model_dump(by_alias=True))
    if isinstance(value, Mapping):
        return {str(key): to_graph(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [to_graph(item) for item in value]
    if isinstance(value, datetime):
        if isinstance(value.tzinfo, ZoneInfo):
            # the driver passes its own DateTime to ZoneInfo.utcoffset: it misreads it
            return value.astimezone(pytz_timezone(value.tzinfo.key))
        return value
    if isinstance(value, time):
        offset = value.utcoffset()
        if offset is None:
            return value
        return value.replace(tzinfo=FixedOffset(int(offset.total_seconds()) // 60))
    if isinstance(value, date | timedelta | Neo4jDuration):
        return value
    if _is_whenever(value) and hasattr(value, "to_stdlib"):
        return to_graph(value.to_stdlib())
    if isinstance(value, SecretStr | SecretBytes):
        raise TypeError(
            "a secret is not written to the graph: declare its field with "
            "Field(stored=False), or store a plain value on purpose"
        )
    return to_graph(to_jsonable_python(value))


def is_map(value: Any) -> bool:
    """Whether a graph value holds a map, which Neo4j does not store as a property."""
    if isinstance(value, list):
        return any(is_map(item) for item in value)
    return isinstance(value, Mapping)


def from_graph(value: Any) -> Any:
    """A value read from the driver as plain Python: dicts, lists and stdlib dates."""
    if isinstance(value, Neo4jDateTime):
        native = value.to_native()
        zone = getattr(native.tzinfo, "zone", None)
        # the driver names zones with pytz, which whenever does not take
        return native.astimezone(ZoneInfo(zone)) if zone else native
    if isinstance(value, Neo4jDate | Neo4jTime):
        return value.to_native()
    if isinstance(value, Neo4jDuration):
        if value.months:
            return value
        return timedelta(
            days=value.days,
            seconds=value.seconds,
            microseconds=value.nanoseconds // 1000,
        )
    if isinstance(value, Neo4jNode | Neo4jRelationship):
        return {key: from_graph(item) for key, item in value.items()}
    if isinstance(value, Neo4jPath):
        return [from_graph(node) for node in value.nodes]
    if isinstance(value, Mapping):
        return {key: from_graph(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [from_graph(item) for item in value]
    return value


def is_union(annotation: Any) -> bool:
    """Whether an annotation is a union, written `X | Y` or `Optional[X]`."""
    # Optional[X] and X | Y are distinct objects until Python 3.14
    return get_origin(annotation) in (Union, UnionType)


def _unwrap(annotation: Any) -> Any:
    while get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    if is_union(annotation):
        members = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(members) == 1:
            return _unwrap(members[0])
    return annotation


def to_whenever(annotation: Any, value: Any) -> Any:
    """A stdlib date or time as the whenever type a field declares, if it does."""
    target = _unwrap(annotation)
    if (
        value is None
        or not isinstance(target, type)
        or target.__module__.partition(".")[0] != "whenever"
        or type(value) is target
    ):
        return value
    name = target.__name__
    if name == "Instant" and isinstance(value, datetime) and value.tzinfo is None:
        # a LocalDateTime read into an Instant is taken as UTC
        value = value.replace(tzinfo=UTC)
    if isinstance(value, _STDLIB.get(name, ())):
        return target(value)
    return value


_STDLIB: dict[str, type | tuple[type, ...]] = {
    "Instant": datetime,
    "ZonedDateTime": datetime,
    "OffsetDateTime": datetime,
    "PlainDateTime": datetime,
    "Date": date,
    "Time": time,
    "TimeDelta": timedelta,
}


@cache
def whenever_fields(model: type[BaseModel]) -> dict[str, Any]:
    """The fields of a model declared with a whenever type, by input key."""
    if "whenever" not in modules:
        return {}
    found: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        target = _unwrap(info.annotation)
        if (
            isinstance(target, type)
            and target.__module__.partition(".")[0] == "whenever"
        ):
            found[info.alias or name] = info.annotation
    return found


def with_whenever(model: type[BaseModel], data: dict[str, Any]) -> dict[str, Any]:
    fields = whenever_fields(model)
    if not fields:
        return data
    return {
        key: to_whenever(fields[key], item) if key in fields else item
        for key, item in data.items()
    }
