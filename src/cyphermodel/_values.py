from collections.abc import Mapping
from decimal import Decimal
from enum import Enum
from functools import cache
from types import UnionType
from typing import Annotated, Any, Union, get_args, get_origin
from uuid import UUID

from neo4j.graph import Node as Neo4jNode
from neo4j.graph import Path as Neo4jPath
from neo4j.graph import Relationship as Neo4jRelationship
from neo4j.time import Date as Neo4jDate
from neo4j.time import DateTime as Neo4jDateTime
from neo4j.time import Duration as Neo4jDuration
from neo4j.time import Time as Neo4jTime
from pydantic import BaseModel, SecretBytes, SecretStr
from pydantic_core import to_jsonable_python
from pytz import timezone as pytz_timezone
from whenever import (
    Date,
    Instant,
    OffsetDateTime,
    PlainDateTime,
    Time,
    TimeDelta,
    ZonedDateTime,
)

from ._errors import ModelDefinitionError

_Moment = Instant | OffsetDateTime | PlainDateTime | ZonedDateTime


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
    # before the sequences: the driver's Duration is a tuple
    if isinstance(value, Neo4jDate | Neo4jDateTime | Neo4jDuration | Neo4jTime):
        return value
    if isinstance(value, list | tuple | set | frozenset):
        return [to_graph(item) for item in value]
    if isinstance(value, _Moment):
        return _to_driver_datetime(value)
    if isinstance(value, Date):
        return Neo4jDate(value.year, value.month, value.day)
    if isinstance(value, Time):
        return Neo4jTime.from_native(value.to_stdlib()).replace(
            nanosecond=value.nanosecond
        )
    if isinstance(value, TimeDelta):
        return Neo4jDuration(nanoseconds=value.total("nanoseconds"))
    if type(value).__module__ == "datetime":
        raise TypeError(
            f"a datetime.{type(value).__name__} is not written to the graph: "
            "use the whenever types"
        )
    if isinstance(value, SecretStr | SecretBytes):
        raise TypeError(
            "a secret is not written to the graph: declare its field with "
            "Field(stored=False), or store a plain value on purpose"
        )
    return to_graph(to_jsonable_python(value))


def _to_driver_datetime(value: _Moment) -> Neo4jDateTime:
    if isinstance(value, Instant):
        value = value.to_fixed_offset()
    native = value.to_stdlib()
    if isinstance(value, ZonedDateTime):
        # the driver passes its own DateTime to ZoneInfo.utcoffset: it misreads it
        native = native.astimezone(pytz_timezone(str(native.tzinfo)))
    return Neo4jDateTime.from_native(native).replace(nanosecond=value.nanosecond)


def _from_driver_datetime(value: Neo4jDateTime) -> _Moment:
    plain = PlainDateTime(
        value.year,
        value.month,
        value.day,
        value.hour,
        value.minute,
        value.second,
        nanosecond=value.nanosecond,
    )
    offset = value.utcoffset()
    if offset is None:
        return plain
    moment = plain.assume_fixed_offset(TimeDelta(offset))
    zone = getattr(value.tzinfo, "zone", None)
    return moment.to_tz(zone) if zone else moment


def is_map(value: Any) -> bool:
    """Whether a graph value holds a map, which Neo4j does not store as a property."""
    if isinstance(value, list):
        return any(is_map(item) for item in value)
    return isinstance(value, Mapping)


def from_graph(value: Any) -> Any:
    """A value read from the driver as plain Python: dicts, lists and whenever dates."""
    if isinstance(value, Neo4jDateTime):
        return _from_driver_datetime(value)
    if isinstance(value, Neo4jDate):
        return Date(value.year, value.month, value.day)
    if isinstance(value, Neo4jTime):
        if value.tzinfo is not None:
            return value
        return Time(value.hour, value.minute, value.second, nanosecond=value.nanosecond)
    if isinstance(value, Neo4jDuration):
        if value.months:
            return value
        return TimeDelta(
            hours=24 * value.days,
            seconds=value.seconds,
            nanoseconds=value.nanoseconds,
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


def unwrap(annotation: Any) -> Any:
    while get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    if is_union(annotation):
        members = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(members) == 1:
            return unwrap(members[0])
    return annotation


def to_declared(annotation: Any, value: Any) -> Any:
    """A date and time read from the graph as the type a field declares."""
    target = unwrap(annotation)
    if target is Instant:
        if isinstance(value, PlainDateTime):
            # a LocalDateTime read into an Instant is taken as UTC
            return value.assume_utc()
        if isinstance(value, OffsetDateTime | ZonedDateTime):
            return value.to_instant()
    if target is OffsetDateTime and isinstance(value, ZonedDateTime):
        return value.to_fixed_offset()
    return value


@cache
def _moment_fields(model: type[BaseModel]) -> dict[str, Any]:
    return {
        info.alias or name: info.annotation
        for name, info in model.model_fields.items()
        if unwrap(info.annotation) in (Instant, OffsetDateTime)
    }


def with_declared(model: type[BaseModel], data: dict[str, Any]) -> dict[str, Any]:
    fields = _moment_fields(model)
    return {
        key: to_declared(fields[key], item) if key in fields else item
        for key, item in data.items()
    }


def check_date_type(owner: str, annotation: Any) -> None:
    target = unwrap(annotation)
    if isinstance(target, type) and target.__module__ == "datetime":
        raise ModelDefinitionError(
            f"{owner} is a datetime.{target.__name__}: declare it with a whenever type"
        )
