from src.graph.graph import Graph
from src.solvers.bcm_solver import BCMSolver
from src.solvers.registry import Registry


class CpSolverFactory(Registry):
    @classmethod
    def create(
        cls,
        strategy: str,
        graph: Graph,
        ub: int,
        lb: int,
        *,
        time_limit: float | None = None,
        workers: int = 8,
    ) -> BCMSolver:
        """Construct a registered CP solver with its runtime options."""
        return cls.get(strategy)(graph, ub, lb, time_limit=time_limit, workers=workers)
