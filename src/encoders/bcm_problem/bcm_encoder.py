from abc import ABC, abstractmethod
from collections.abc import Hashable

from src.bcm.bcm_problem import BCMProblem
from src.variables.variable_manager import VariableManager


class BCMEncoder(ABC):
    """Lớp cơ sở cho mọi encoder BCM.

    Cờ phá đối xứng (dùng chung cho mọi encoder con):
      - break_translation: phá đối xứng tịnh tiến (ít nhất một đỉnh ở nhãn nhỏ nhất).
      - break_reflection:  phá đối xứng phản chiếu (ép một chiều trên cạnh nặng nhất).
    Encoder con tự quyết định cách hiện thực; lớp cha chỉ lưu cờ.
    """

    def __init__(
        self,
        bcm_problem: BCMProblem,
        break_translation: bool = True,
        break_reflection: bool = True,
    ):
        self.bcm_problem = bcm_problem
        self.vm = VariableManager()
        self.cardinality_encoder = None  # This will be set in subclasses
        self.break_translation = break_translation
        self.break_reflection = break_reflection

    def encode(self) -> list[list[int]]:
        """Build vertex, distance, and symmetry-breaking clauses."""
        clauses = []
        clauses.extend(self.encode_vertex_constraint())
        clauses.extend(self.encode_distance_constraint())
        clauses.extend(self.encode_symmetry_breaking())
        return clauses

    def get_var(self, key: Hashable) -> int:
        """Return the SAT variable ID for a logical key."""
        return self.vm.get_var(key)

    @abstractmethod
    def encode_vertex_constraint(self) -> list[list[int]]:
        """Encode the requirement that every vertex receives one label."""

    @abstractmethod
    def encode_distance_constraint(self) -> list[list[int]]:
        """Ràng buộc khoảng cách trên cạnh. Encoder con có thể gộp phá đối xứng
        phản chiếu vào đây khi `self.break_reflection` là True."""

    @abstractmethod
    def span_assumptions(self, k: int) -> list[int] | None:
        """Literal ép span <= k. Trả None nếu k chắc chắn UNSAT."""

    @abstractmethod
    def decode_ends(self, model: set[int]) -> dict[int, int]:
        """Giải mã model SAT thành {vertex_id: thời điểm kết thúc}."""

    def encode_bound_constraint(self) -> list[list[int]]:
        """Clause phụ trợ cho span bound (độc lập với K). Mặc định không có."""
        return []

    def encode_symmetry_breaking(self) -> list[list[int]]:
        """Clause phụ trợ cho symmetry breaking (độc lập với K). Mặc định không có.
        Encoder con nên tôn trọng `self.break_translation` (và `self.break_reflection`
        nếu phần phản chiếu nằm ở đây)."""
        return []

    def number_of_clauses(self) -> int:
        """Return the number of clauses produced by `encode`."""
        return len(self.encode())

    def number_of_variables(self) -> int:
        """Return the number of SAT variables allocated so far."""
        return self.vm.number_of_variables()
