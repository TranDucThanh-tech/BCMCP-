from src.graph.graph import Graph


class BCMProblem:
    """A bandwidth-consecutive multicoloring problem instance."""

    def __init__(self, graph: Graph, span: int) -> None:
        """Store the graph and maximum color span."""
        self.graph = graph
        self.span = span

    def get_graph(self) -> Graph:
        """Return the graph associated with the problem."""
        return self.graph

    def get_span(self) -> int:
        """Return the maximum color span."""
        return self.span
