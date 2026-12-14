from cyphermodel import Field, Node, Relationship


class Person(Node):
    name: str = Field(primary_key=True)
    born: int | None = None


class Movie(Node):
    title: str = Field(primary_key=True)
    released: int = Field(index=True)


class ActsIn(Relationship[Person, Movie]):
    roles: list[str] = []
