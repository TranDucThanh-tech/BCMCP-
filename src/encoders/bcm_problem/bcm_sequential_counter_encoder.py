from dataclasses import dataclass

from src.bcm.bcm_problem import BCMProblem
from src.encoders.bcm_problem.bcm_encoder import BCMEncoder
from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory
from src.encoders.bcm_problem.order_common import (
    OrderDomain,
    make_clause,
    split_reflection_edge,
    unique_edges,
)
from src.encoders.cardinality.sequential_counter_encoder import SequentialCounterEncoder
from src.graph.vertex import Vertex


@dataclass(frozen=True)
class VertexDomain(OrderDomain):
    """OrderDomain có thêm biến X cho từng nhãn."""

    x: list[int]  # x[i]: end == weight + i

    def eq(self, label: int) -> int:
        return self.x[label - self.weight]


@BCMEncoderFactory.register("sequential_counter")
class BCMSequentialCounterEncoder(BCMEncoder):
    """Sequential counter cho BCM, với P_{v,i} = [end_v <= w_v + i].

    Với mỗi cạnh (u, v, e):
        end_v >= end_u + e + w_v   hoặc   end_u >= end_v + e + w_u

    break_translation: ít nhất một đỉnh có end = w(v).
    break_reflection : trên cạnh nặng nhất chỉ cho phép "a trước b".
    incremental_mode : ép span <= k bằng biến P ("order") hoặc biến X ("x").
    """

    INCREMENTAL_MODES = ("order", "x")

    def __init__(
        self,
        bcm_problem: BCMProblem,
        break_translation: bool = False,
        break_reflection: bool = False,
        incremental_mode: str = "order",
    ):
        super().__init__(bcm_problem, break_translation, break_reflection)
        if incremental_mode not in self.INCREMENTAL_MODES:
            raise ValueError(
                f"incremental_mode phải thuộc {self.INCREMENTAL_MODES}, "
                f"nhận {incremental_mode!r}"
            )
        self.incremental_mode = incremental_mode
        self.cardinality_encoder = SequentialCounterEncoder(self.vm)
        self.graph = bcm_problem.get_graph()
        self.span = bcm_problem.get_span()  # horizon = UB
        self.domains: dict[int, VertexDomain] = {}

    # ---------------------------------------------------------------- vertices
    def encode_vertex_constraint(self) -> list[list[int]]:
        """Mỗi đỉnh có đúng một thời điểm kết thúc."""
        clauses: list[list[int]] = []
        for v in self.graph.get_vertices():
            if self.span < v.weight:
                raise ValueError(
                    f"horizon {self.span} < weight {v.weight} of vertex {v.id}"
                )
            keys = [("X", v.id, c) for c in range(v.weight, self.span + 1)]
            vertex_clauses, prefix = (
                self.cardinality_encoder.encode_exactly_one_with_prefix(keys)
            )
            clauses.extend(vertex_clauses)

            size = self.span - v.weight  # số nhãn c mà [end <= c] còn là biến
            if len(prefix) < size:
                raise RuntimeError(f"prefix của đỉnh {v.id} thiếu biến")
            self.domains[v.id] = VertexDomain(
                weight=v.weight,
                span=self.span,
                s=[-p for p in prefix[:size]],  # [end >= w+1+i] = ¬P_i
                x=[self.get_var(k) for k in keys],
            )
        return clauses

    # ---------------------------------------------------------------- edges
    def encode_distance_constraint(self) -> list[list[int]]:
        if not self.domains:
            raise RuntimeError(
                "gọi encode_vertex_constraint() trước encode_distance_constraint()"
            )
        clauses, edges = split_reflection_edge(
            unique_edges(self.graph), self.domains, self.break_reflection
        )

        pruned = self._pruned_labels(edges)
        for vid, labels in pruned.items():
            clauses.extend([-self.domains[vid].eq(c)] for c in sorted(labels))

        for a, b, e in edges:
            clauses.extend(self._either_order(a, b, e, pruned))
        return clauses

    def _pruned_labels(self, edges) -> dict[int, set[int]]:
        """Nhãn mà đỉnh kia không còn chỗ đặt cả phía trước lẫn phía sau."""
        pruned: dict[int, set[int]] = {}
        for a, b, e in edges:
            for u, v in ((a, b), (b, a)):
                du, dv = self.domains[u], self.domains[v]
                bad = [
                    c for c in du.labels()
                    if c + e + dv.weight > self.span          # không đặt sau được
                    and c - e - du.weight < dv.weight         # không đặt trước được
                ]
                if bad:
                    pruned.setdefault(u, set()).update(bad)
        return pruned

    def _either_order(self, a, b, e, pruned) -> list[list[int]]:
        """end_r = c  ->  end_o >= c + e + w_o  hoặc  end_o <= c - e - w_r."""
        # r là đỉnh weight lớn hơn (hòa thì lấy b)
        r, o = (a, b) if self.domains[a].weight > self.domains[b].weight else (b, a)
        dr, do = self.domains[r], self.domains[o]
        skip = pruned.get(r, set())
        candidates = (
            make_clause(
                -dr.eq(c),
                do.ge(c + e + do.weight),
                do.le(c - e - dr.weight),
            )
            for c in dr.labels()
            if c not in skip
        )
        return [cl for cl in candidates if cl is not None]

    # ---------------------------------------------------------------- symmetry
    def encode_symmetry_breaking(self) -> list[list[int]]:
        """Ít nhất một đỉnh có end = w(v)."""
        vertices = self.graph.get_vertices()
        if not self.break_translation or not vertices:
            return []
        return [[self.get_var(("X", v.id, v.weight)) for v in vertices]]

    # ---------------------------------------------------------------- incremental
    def span_assumptions(self, k: int) -> list[int] | None:
        """Literal ép span <= k; None nếu chắc chắn UNSAT."""
        if k >= self.span:
            return []
        if any(k < d.weight for d in self.domains.values()):
            return None
        if self.incremental_mode == "order":
            return [d.le(k) for d in self.domains.values()]
        return [
            -d.eq(c)
            for d in self.domains.values()
            for c in range(k + 1, self.span + 1)
        ]

    # ---------------------------------------------------------------- output
    def decode_ends(self, model: set[int]) -> dict[int, int]:
        return {
            vid: c
            for vid, d in self.domains.items()
            for c in d.labels()
            if d.eq(c) in model
        }

    def le(self, vertex: Vertex, label: int) -> int:
        """Literal cho 'đỉnh kết thúc không muộn hơn label'."""
        lit = self.domains[vertex.id].le(label)
        if not isinstance(lit, int):
            raise ValueError(f"le(v={vertex.id}, {label}) là hằng, không phải biến")
        return lit