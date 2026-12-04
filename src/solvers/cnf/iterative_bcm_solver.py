from abc import abstractmethod

from src.solvers.bcm_solver import SolveResult
from src.solvers.cnf.cnf_bcm_solver import CnfBCMSolver


class IterativeBCMSolver(CnfBCMSolver):
    """Template method: vòng lặp giảm K viết một lần."""

    @abstractmethod
    def solve_with_span_at_most(self, k: int) -> dict[int, int] | None:
        """Màu cuối của từng đỉnh nếu có nghiệm span <= k, ngược lại None."""

    def prepare(self) -> None:
        """Prepare resources required by the solver."""

    def close(self) -> None:
        """Release resources acquired during preparation."""

    def run(self) -> SolveResult:
        """Search decreasing span bounds and return the best solution found."""
        try:
            self.prepare()
        except ValueError:  # encoder báo UB không hợp lệ
            self.close()
            return SolveResult(None, None)

        try:
            best_span, best_ends, k = None, None, self.ub
            while k >= self.lb:
                ends = self.solve_with_span_at_most(k)
                if ends is None:
                    return SolveResult(
                        best_span, best_ends, proven_optimal=best_span is not None
                    )
                best_span, best_ends = max(ends.values()), ends

                # benchmark gắn on_improve để giữ lời giải tốt nhất khi timeout
                on_improve = getattr(self, "on_improve", None)
                if on_improve:
                    on_improve(best_span, best_ends)

                k = best_span - 1
            return SolveResult(best_span, best_ends, proven_optimal=True)
        finally:
            self.close()
