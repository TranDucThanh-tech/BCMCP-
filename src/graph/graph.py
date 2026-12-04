from collections.abc import Iterable

from src.graph.edge import Edge
from src.graph.vertex import Vertex


class Graph:
    """An undirected weighted graph indexed by vertex ID."""

    def __init__(self, vertices: Iterable[Vertex] = ()) -> None:
        """Create a graph and add any initial vertices."""
        self._vertices: dict[int, Vertex] = {}
        self._edges: list[Edge] = []
        self._adjacency: dict[int, list[Edge]] = {}

        for vertex in vertices:
            self.add_vertex(vertex)

    def add_vertex(self, vertex: Vertex) -> None:
        """Add a vertex, raising `ValueError` if its ID is already present."""
        if vertex.id in self._vertices:
            raise ValueError(f"Vertex {vertex.id} already exists.")

        self._vertices[vertex.id] = vertex
        self._adjacency[vertex.id] = []

    def add_edge(self, u_id: int, v_id: int, weight: int) -> None:
        """Add an edge between existing vertices.

        Raises:
            ValueError: If an endpoint is missing, the edge is a self-loop, or
                its weight is negative.
        """
        if u_id == v_id:
            raise ValueError("Self-loops are not supported by add_edge().")

        if u_id not in self._vertices:
            raise ValueError(f"Vertex {u_id} does not exist.")

        if v_id not in self._vertices:
            raise ValueError(f"Vertex {v_id} does not exist.")

        if weight < 0:
            raise ValueError("Edge weight must be non-negative.")

        u = self._vertices[u_id]
        v = self._vertices[v_id]

        edge = Edge(u=u, v=v, weight=weight)

        self._edges.append(edge)
        self._adjacency[u_id].append(edge)
        self._adjacency[v_id].append(edge)

    def get_vertex(self, vertex_id: int) -> Vertex:
        """Return the vertex with the given ID."""
        return self._vertices[vertex_id]

    def get_vertices(self) -> list[Vertex]:
        """Return the graph's vertices in insertion order."""
        return list(self._vertices.values())

    def get_edges(self) -> list[Edge]:
        """Return the graph's edges in insertion order."""
        return list(self._edges)

    def get_adjacent_edges(self, vertex_id: int) -> list[Edge]:
        """Return edges incident to a vertex.

        Raises:
            ValueError: If the vertex ID is not in the graph.
        """
        if vertex_id not in self._vertices:
            raise ValueError(f"Vertex {vertex_id} does not exist.")

        return list(self._adjacency[vertex_id])

    def get_neighbors(self, vertex_id: int) -> list[Vertex]:
        """Return the vertices adjacent to the given vertex."""
        neighbors = []

        for edge in self.get_adjacent_edges(vertex_id):
            if edge.u.id == vertex_id:
                neighbors.append(edge.v)
            else:
                neighbors.append(edge.u)

        return neighbors

    def get_vertex_count(self) -> int:
        """Return the number of vertices."""
        return len(self._vertices)

    def get_edge_count(self) -> int:
        """Return the number of edges."""
        return len(self._edges)

    def get_max_vertex_weight(self) -> int:
        """Return the largest vertex weight, or zero for an empty graph."""
        if not self._vertices:
            return 0

        return max(vertex.weight for vertex in self._vertices.values())

    def __repr__(self) -> str:
        return (
            f"Graph(vertices={self.get_vertex_count()}, edges={self.get_edge_count()})"
        )
