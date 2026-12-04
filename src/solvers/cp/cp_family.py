from argparse import ArgumentParser, Namespace

from src.graph.graph import Graph
from src.solvers.bcm_solver import BCMSolver
from src.solvers.cp.cp_solver_factory import CpSolverFactory
from src.solvers.family import SolverFamily, SolverFamilyFactory


@SolverFamilyFactory.register("cp")
class CpFamily(SolverFamily):
    @classmethod
    def add_arguments(cls, parser: ArgumentParser) -> None:
        """Add CP-SAT options to the command-line parser."""
        g = parser.add_argument_group("cp")
        g.add_argument("--time-limit", type=float, default=None)
        g.add_argument("--workers", type=int, default=8)

    @classmethod
    def create(
        cls, strategy: str, graph: Graph, ub: int, lb: int, args: Namespace
    ) -> BCMSolver:
        """Create a CP solver using the selected strategy and options."""
        return CpSolverFactory.create(
            strategy, graph, ub, lb, time_limit=args.time_limit, workers=args.workers
        )

    @classmethod
    def strategies(cls) -> list[str]:
        """Return the registered CP solver strategies."""
        return CpSolverFactory.names()
