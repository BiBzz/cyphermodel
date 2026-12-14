from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import Field as PydanticField
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined


@dataclass(frozen=True, slots=True)
class GraphField:
    """Graph options of a field, carried in the metadata of its `FieldInfo`."""

    primary_key: bool = False
    unique: bool = False
    index: bool = False
    stored: bool = True


def Field(  # noqa: N802
    *,
    default: Any = PydanticUndefined,
    default_factory: Callable[[], Any] | None = None,
    primary_key: bool = False,
    unique: bool = False,
    index: bool = False,
    stored: bool = True,
    **kwargs: Any,
) -> Any:
    """Declare a property with its graph options; other arguments go to Pydantic.

    `primary_key` identifies the node for `MERGE`, `unique` and `index` are applied
    by `Graph.create_all()`, and `stored=False` keeps the field out of the graph.
    """
    if default_factory is not None:
        kwargs["default_factory"] = default_factory
    info: FieldInfo = PydanticField(default=default, **kwargs)
    info.metadata.append(
        GraphField(primary_key=primary_key, unique=unique, index=index, stored=stored)
    )
    return info


def graph_field(info: FieldInfo) -> GraphField:
    for item in info.metadata:
        if isinstance(item, GraphField):
            return item
    return GraphField()
