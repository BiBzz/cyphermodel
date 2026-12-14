class CypherModelError(Exception):
    """Base class of the errors CypherModel raises."""


class ModelDefinitionError(CypherModelError, TypeError):
    """A node or relationship model cannot be mapped to the graph."""


class MissingEndpointError(CypherModelError):
    """A relationship was committed while one of its nodes is not in the graph."""


class NoResultFound(CypherModelError):
    """A query expected to return one row returned none."""


class MultipleResultsFound(CypherModelError):
    """A query expected to return at most one row returned more."""
