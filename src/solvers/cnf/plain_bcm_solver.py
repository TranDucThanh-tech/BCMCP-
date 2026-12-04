from pysat.solvers import Solver

from src.solvers.cnf.cnf_solver_factory import CnfSolverFactory
from src.solvers.cnf.iterative_bcm_solver import IterativeBCMSolver


@CnfSolverFactory.register("plain")
class PlainBCMSolver(IterativeBCMSolver):
    # plain không dùng span_assumptions nên incremental_mode của encoder không có tác dụng.
    ignores_incremental_mode = True

    def prepare(self) -> None:
        """Cache the largest vertex weight used to reject impossible bounds."""
        self.max_weight = max(v.weight for v in self.graph.get_vertices())

    def solve_with_span_at_most(self, k: int) -> dict[int, int] | None:
        """Encode and solve one span bound, returning labels if satisfiable."""
        if k < self.max_weight:
            return None  # có đỉnh không thể kết thúc <= k

        # Mỗi K encode lại từ đầu nên t_encode/t_load được cộng dồn qua các vòng.
        with self.clock("t_encode"):
            encoder = self.make_encoder(k)
            self.encoder = (
                encoder  # để benchmark đọc được số biến/mệnh đề (của K gần nhất)
            )
            clauses = self.encode_all(encoder)
        with self.clock("t_load"):
            solver = Solver(name=self.sat_solver_name, bootstrap_with=clauses)
        try:
            with self.clock("t_solve"):
                sat = solver.solve()
            self.timing["n_sat_calls"] += 1
            if not sat:
                return None
            return encoder.decode_ends({l for l in solver.get_model() if l > 0})
        finally:
            solver.delete()
