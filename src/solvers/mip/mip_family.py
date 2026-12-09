from argparse import ArgumentParser, Namespace

from src.graph.graph import Graph
from src.solvers.bcm_solver import BCMSolver
from src.solvers.family import SolverFamily, SolverFamilyFactory
from src.solvers.mip.mip_solver_factory import MipSolverFactory


@SolverFamilyFactory.register("mip")
class MipFamily(SolverFamily):
    @classmethod
    def add_arguments(cls, parser: ArgumentParser) -> None:
        """Add MIP options to the command-line parser.

        Không khai báo --time-limit ở đây để khỏi trùng tên giữa các family.
        Giới hạn thời gian do tầng chạy (vd benchmark --timeout) quản lý.
        """
        g = parser.add_argument_group("mip")
        g.add_argument("--mip-workers", type=int, default=8)
    @classmethod
    def create(
        cls, strategy: str, graph: Graph, ub: int, lb: int, args: Namespace
    ) -> BCMSolver:
        """Create a MIP solver using the selected strategy and options."""
        return MipSolverFactory.create(
            strategy,
            graph,
            ub,
            lb,
            time_limit=getattr(args, "time_limit", None),
            workers=args.mip_workers,
        )

    @classmethod
    def strategies(cls) -> list[str]:
        """Return the registered MIP solver strategies."""
        return MipSolverFactory.names()