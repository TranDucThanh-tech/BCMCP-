import time
from collections.abc import Iterator
from contextlib import contextmanager

from src.bcm.bcm_problem import BCMProblem
from src.encoders.bcm_problem.bcm_encoder import BCMEncoder
from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory
from src.graph.graph import Graph
from src.solvers.bcm_solver import BCMSolver


class CnfBCMSolver(BCMSolver):
    """Nhóm solver dùng encoder CNF.

    encoder_options: tham số thêm cho constructor của encoder
    (break_translation, break_reflection, incremental_mode, ...). Rỗng = dùng mặc định encoder.

    timing: thời gian cộng dồn (giây, perf_counter) qua mọi vòng giảm K:
      t_encode    : sinh mệnh đề (dựng encoder + encode_*), chưa nạp vào SAT solver
      t_load      : nạp mệnh đề vào SAT solver (Solver(bootstrap_with=...))
      t_solve     : tổng thời gian các lần gọi solve()
      n_sat_calls : số lần gọi solve()
    """

    def __init__(
        self,
        graph: Graph,
        ub: int,
        lb: int = 1,
        *,
        encoder_name: str,
        sat_solver_name: str = "cadical153",
        encoder_options: dict | None = None,
    ):
        super().__init__(graph, ub, lb)
        self.encoder_name = encoder_name
        self.sat_solver_name = sat_solver_name
        self.encoder_options = dict(encoder_options or {})
        self.timing = {"t_encode": 0.0, "t_load": 0.0, "t_solve": 0.0, "n_sat_calls": 0}

    @contextmanager
    def clock(self, key: str) -> Iterator[None]:
        """Cộng dồn thời gian của khối lệnh vào self.timing[key], kể cả khi có exception."""
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.timing[key] += time.perf_counter() - t0

    @staticmethod
    def encode_all(encoder: BCMEncoder) -> list[list[int]]:
        """Bộ mệnh đề đầy đủ, dùng chung cho mọi solver để so sánh công bằng.
        Gồm cả encode_symmetry_breaking() (phá đối xứng tịnh tiến) và
        encode_bound_constraint(); thứ tự giữ nguyên vì encoder con có thể cần
        encode_vertex_constraint() chạy trước encode_distance_constraint()."""
        return (
            encoder.encode_vertex_constraint()
            + encoder.encode_distance_constraint()
            + encoder.encode_symmetry_breaking()
            + encoder.encode_bound_constraint()
        )

    def make_encoder(self, span: int) -> BCMEncoder:
        """Điểm duy nhất tạo encoder, để mọi solver dùng chung cùng một cấu hình."""
        return BCMEncoderFactory.create(
            self.encoder_name, BCMProblem(self.graph, span), **self.encoder_options
        )
