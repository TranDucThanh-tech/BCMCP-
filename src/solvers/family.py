from abc import ABC, abstractmethod
from argparse import ArgumentParser, Namespace

from src.graph.graph import Graph
from src.solvers.bcm_solver import BCMSolver
from src.solvers.registry import Registry


class SolverFamily(ABC):
    """Một họ solver: tự khai báo tham số dòng lệnh, tự tạo solver từ args."""

    @classmethod
    def add_arguments(cls, parser: ArgumentParser) -> None:
        """Họ tự thêm tham số của mình. Mặc định không có."""

    @classmethod
    @abstractmethod
    def create(
        cls, strategy: str, graph: Graph, ub: int, lb: int, args: Namespace
    ) -> BCMSolver:
        """Construct a solver for the selected strategy."""

    @classmethod
    @abstractmethod
    def strategies(cls) -> list[str]:
        """Return the strategies supported by this family."""


class SolverFamilyFactory(Registry):
    @classmethod
    def create(
        cls,
        family: str,
        strategy: str,
        graph: Graph,
        ub: int,
        lb: int,
        args: Namespace,
    ) -> BCMSolver:
        """Create a solver from its family and strategy names."""
        return cls.get(family).create(strategy, graph, ub, lb, args)
