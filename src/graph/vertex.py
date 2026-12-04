from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Vertex:
    """A graph vertex with an ID and a positive multiplicity weight."""

    id: int
    weight: int
