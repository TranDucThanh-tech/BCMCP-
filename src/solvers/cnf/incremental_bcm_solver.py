from pysat.solvers import Solver

from src.solvers.cnf.cnf_solver_factory import CnfSolverFactory
from src.solvers.cnf.iterative_bcm_solver import IterativeBCMSolver


@CnfSolverFactory.register("incremental")
class IncrementalBCMSolver(IterativeBCMSolver):
    def prepare(self) -> None:
        """Create the encoder and initialize the incremental SAT solver."""
        with self.clock("t_encode"):
            self.encoder = self.make_encoder(self.ub)
            clauses = self.encode_all(self.encoder)
        with self.clock("t_load"):
            self.solver = Solver(name=self.sat_solver_name, bootstrap_with=clauses)

    def solve_with_span_at_most(self, k: int) -> dict[int, int] | None:
        """Solve under a span bound, returning decoded labels when satisfiable."""
        assumptions = self.encoder.span_assumptions(k)
        if assumptions is None:
            return None
        with self.clock("t_solve"):
            sat = self.solver.solve(assumptions=assumptions)
        self.timing["n_sat_calls"] += 1
        if not sat:
            return None
        return self.encoder.decode_ends({l for l in self.solver.get_model() if l > 0})

    def close(self) -> None:
        """Release the incremental SAT solver if it was initialized."""
        solver = getattr(self, "solver", None)
        if solver is not None:
            solver.delete()
