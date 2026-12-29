from __future__ import annotations

from collections.abc import Collection
from contextvars import ContextVar
from functools import cache
from re import compile as compile_pattern
from types import NoneType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Generic,
    TypeVar,
    dataclass_transform,
    get_args,
)

from pydantic import BaseModel
from pydantic import Field as PydanticField
from pydantic._internal._model_construction import (
    ModelMetaclass,
    build_lenient_weakvaluedict,
)
from pydantic._internal._typing_extra import parent_frame_namespace
from pydantic.fields import FieldInfo

from ._errors import ModelDefinitionError
from ._expression import Property, check_identifier
from ._fields import Field, graph_field
from ._values import check_date_type, is_map, is_union, to_graph

_WORD_BOUNDARY = compile_pattern(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

# while pydantic builds a model, a field read on a class must not be an expression
_building: ContextVar[bool] = ContextVar("_building", default=False)


def relationship_type(class_name: str) -> str:
    return _WORD_BOUNDARY.sub("_", class_name).upper()


def property_name(name: str, info: FieldInfo) -> str:
    for alias in (info.validation_alias, info.serialization_alias):
        if alias is not None and alias != (info.alias or name):
            raise ModelDefinitionError(
                f"field {name!r} has a validation or serialization alias of its "
                "own: give it one alias, which is also its property name"
            )
    return check_identifier(info.alias or name, "property")


@dataclass_transform(
    kw_only_default=True, field_specifiers=(Field, PydanticField, FieldInfo)
)
class GraphMeta(ModelMetaclass):
    def __new__(
        mcs,
        name: str,
        bases: tuple[type[Any], ...],
        namespace: dict[str, Any],
        **kwargs: Any,
    ) -> type:
        if kwargs.pop("__pydantic_reset_parent_namespace__", True):
            # read from the frame defining the class, not from this one
            namespace["__pydantic_parent_namespace__"] = build_lenient_weakvaluedict(
                parent_frame_namespace()
            )
        token = _building.set(True)
        try:
            return super().__new__(
                mcs,
                name,
                bases,
                namespace,
                __pydantic_reset_parent_namespace__=False,
                **kwargs,
            )
        finally:
            _building.reset(token)

    if not TYPE_CHECKING:
        # hidden from type checkers, so that a misspelt property stays an error

        def __getattr__(cls, name):
            if not name.startswith("_") and not _building.get():
                properties = cls.__dict__.get("__graph_properties__")
                if properties is not None and name in properties:
                    return Property(cls, properties[name])
                fields = cls.__dict__.get("__pydantic_fields__")
                if fields is not None and name in fields:
                    raise AttributeError(
                        f"{cls.__name__}.{name} is not stored in the graph, "
                        "so it cannot be queried"
                    )
            return super().__getattr__(name)


class GraphModel(BaseModel, metaclass=GraphMeta):
    """Base of node and relationship models.

    Subclass it to share fields between node models without sharing a label:
    `class Keyed(GraphModel)`, then `class Person(Keyed, Node)`.
    """

    __graph_properties__: ClassVar[dict[str, str]] = {}

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        properties: dict[str, str] = {}
        for name, info in cls.model_fields.items():
            options = graph_field(info)
            if cls._is_endpoint(name):
                continue
            if not options.stored:
                if options.primary_key or options.unique or options.index:
                    raise ModelDefinitionError(
                        f"{cls.__name__}.{name} is not stored, so it cannot be "
                        "a primary key, unique or indexed"
                    )
                if info.is_required():
                    raise ModelDefinitionError(
                        f"{cls.__name__}.{name} is not stored, so it needs a "
                        "default to be read back"
                    )
                continue
            check_date_type(f"{cls.__name__}.{name}", info.annotation)
            properties[name] = property_name(name, info)
        cls.__graph_properties__ = properties

    @classmethod
    def _is_endpoint(cls, name: str) -> bool:
        return False

    @classmethod
    def model_rebuild(
        cls,
        *,
        force: bool = False,
        raise_errors: bool = True,
        _parent_namespace_depth: int = 2,
        _types_namespace: Any = None,
    ) -> bool | None:
        token = _building.set(True)
        try:
            return super().model_rebuild(
                force=force,
                raise_errors=raise_errors,
                _parent_namespace_depth=_parent_namespace_depth + 1,
                _types_namespace=_types_namespace,
            )
        finally:
            _building.reset(token)


def graph_properties(instance: GraphModel) -> dict[str, Any]:
    """The properties of a model written to the graph, by property name."""
    properties: dict[str, Any] = {}
    for name, prop in type(instance).__graph_properties__.items():
        value = to_graph(getattr(instance, name))
        if is_map(value):
            raise ModelDefinitionError(
                f"{type(instance).__name__}.{name} holds a map, which Neo4j "
                "cannot store as a property: use nodes, or a JSON string"
            )
        properties[prop] = value
    return properties


@cache
def nullable_properties(model: type[GraphModel]) -> list[str]:
    """Required fields that accept None, read as None when the property is absent."""
    return [
        model.__graph_properties__[name]
        for name, info in model.model_fields.items()
        if name in model.__graph_properties__
        and info.is_required()
        and _accepts_none(info.annotation)
    ]


def _accepts_none(annotation: Any) -> bool:
    if annotation is Any or annotation is None or annotation is NoneType:
        return True
    if is_union(annotation):
        return any(_accepts_none(arg) for arg in get_args(annotation))
    return False


def is_concrete(cls: type[BaseModel]) -> bool:
    metadata = cls.__pydantic_generic_metadata__
    return metadata["origin"] is None and not metadata["parameters"]


class Node(GraphModel):
    """A node model: its label is the class name, or `__label__`.

    Its nodes also carry the labels of the node models it inherits from.
    """

    __label__: ClassVar[str] = "Node"
    __inherited_labels__: ClassVar[tuple[str, ...]] = ()
    __primary_key__: ClassVar[str | None] = None

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        if not is_concrete(cls):
            return
        if "__label__" not in cls.__dict__:
            cls.__label__ = cls.__name__
        check_identifier(cls.__label__, "label")
        inherited = [
            base.__label__
            for base in cls.__mro__[1:]
            if issubclass(base, Node) and base is not Node and is_concrete(base)
        ]
        cls.__inherited_labels__ = tuple(dict.fromkeys(inherited))
        keys = [
            name
            for name, info in cls.model_fields.items()
            if graph_field(info).primary_key
        ]
        if len(keys) > 1:
            raise ModelDefinitionError(
                f"{cls.__name__} declares several primary keys: {', '.join(keys)}"
            )
        cls.__primary_key__ = keys[0] if keys else None


def node_models(base: type[Node] = Node) -> list[type[Node]]:
    """The node models defined so far that inherit from this one."""
    found: dict[type[Node], None] = {}
    pending = list(base.__subclasses__())
    while pending:
        model = pending.pop(0)
        if model not in found:
            found[model] = None
            pending.extend(model.__subclasses__())
    return [model for model in found if is_concrete(model)]


def most_precise(model: type[Node], labels: Collection[str]) -> type[Node]:
    """The subclass a node with these labels belongs to, or the model itself."""
    matching = [
        candidate
        for candidate in node_models(model)
        if candidate.__label__ in labels
        # a subclass that reuses the label of its base is only a view of it
        and candidate.__label__ not in candidate.__inherited_labels__
    ]
    leaves = [
        candidate
        for candidate in matching
        if not any(
            other is not candidate and issubclass(other, candidate)
            for other in matching
        )
    ]
    return leaves[0] if len(leaves) == 1 else model


def primary_key(model: type[Node]) -> tuple[str, str]:
    """The field name and the property name of a node model's primary key."""
    if model.__primary_key__ is None:
        raise ModelDefinitionError(
            f"{model.__name__} has no primary key: declare one with "
            "Field(primary_key=True) to write it or find it by key"
        )
    return model.__primary_key__, model.__graph_properties__[model.__primary_key__]


def key_of(node: Node) -> Any:
    """The primary key value of a node, as sent to the graph."""
    return to_graph(getattr(node, primary_key(type(node))[0]))


S = TypeVar("S", bound=Node)
T = TypeVar("T", bound=Node)


class Relationship(GraphModel, Generic[S, T]):
    """A relationship model from a `source` node to a `target` node.

    Its type is the class name in upper snake case, or `__type__`. Several classes
    may share a type, one per pair of node models.
    """

    __type__: ClassVar[str] = "RELATIONSHIP"

    source: S
    target: T

    @classmethod
    def _is_endpoint(cls, name: str) -> bool:
        return name in ("source", "target")

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        if not is_concrete(cls):
            return
        if "__type__" not in cls.__dict__:
            cls.__type__ = relationship_type(cls.__name__)
        check_identifier(cls.__type__, "relationship type")
        for end in ("source", "target"):
            annotation = cls.model_fields[end].annotation
            if not (isinstance(annotation, type) and issubclass(annotation, Node)):
                raise ModelDefinitionError(
                    f"{cls.__name__}.{end} must be a node model, "
                    f"as in Relationship[Person, Movie]; got {annotation!r}"
                )


def endpoint(model: type[Relationship[Any, Any]], end: str) -> type[Node]:
    annotation = model.model_fields[end].annotation
    assert isinstance(annotation, type) and issubclass(annotation, Node)
    return annotation


def check_endpoints(instance: Relationship[Any, Any]) -> None:
    for end in ("source", "target"):
        declared = endpoint(type(instance), end)
        node = getattr(instance, end)
        if not isinstance(node, declared):
            raise TypeError(
                f"{type(instance).__name__}.{end} is a {type(node).__name__}, "
                f"not a {declared.__name__}"
            )
