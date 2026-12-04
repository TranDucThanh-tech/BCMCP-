from dataclasses import dataclass

from src.graph.vertex import Vertex


@dataclass(frozen=True, slots=True)
class Edge:
    """An undirected weighted edge between two vertices."""

    u: Vertex
    v: Vertex
    weight: int
