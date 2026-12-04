from abc import ABC, abstractmethod
from dataclasses import dataclass

from src.graph.graph import Graph


@dataclass
class SolveResult:
    span: int | None  # None nếu không có nghiệm
    ends: dict[int, int] | None  # màu cuối của từng đỉnh
    proven_optimal: bool = False


class BCMSolver(ABC):
    """Base contract for solvers that accept a graph and span bounds."""

    def __init__(self, graph: Graph, ub: int, lb: int = 1) -> None:
        self.graph = graph
        self.ub = ub
        self.lb = lb

    on_improve = None  # benchmark sẽ gán callback vào đây

    def _report_improvement(self, span, ends):
        self.best_span, self.best_ends = span, ends
        if self.on_improve:
            self.on_improve(span, ends)

    @abstractmethod
    def run(self) -> SolveResult:
        """Run the solver and return its best solution result."""
