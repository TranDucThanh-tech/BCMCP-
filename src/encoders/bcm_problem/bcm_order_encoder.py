from src.bcm.bcm_problem import BCMProblem
from src.encoders.bcm_problem.bcm_encoder import BCMEncoder
from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory
from src.encoders.bcm_problem.order_common import (
    OrderDomain,
    make_clause,
    split_reflection_edge,
    unique_edges,
)

Interval = tuple[int, int]


def _merge(intervals: list[Interval]) -> list[Interval]:
    """Gộp các đoạn chồng nhau hoặc kề nhau."""
    merged: list[Interval] = []
    for lo, hi in sorted(intervals):
        if merged and lo <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


@BCMEncoderFactory.register("order")
class BCMOrderOnlyEncoder(BCMEncoder):
    """Order encoding chỉ dùng biến G_{v,c} = [end_v >= c].

    Với cạnh (r, o, e):
        end_r = c  ->  end_o >= c + e + w_o  hoặc  end_o <= c - e - w_r.
    Giả định w >= 1 và e >= 0.
    """

    def __init__(
        self,
        bcm_problem: BCMProblem,
        break_translation: bool = True,
        break_reflection: bool = True,
    ):
        super().__init__(bcm_problem, break_translation, break_reflection)
        self.graph = bcm_problem.get_graph()
        self.span = bcm_problem.get_span()  # horizon = UB
        self.domains: dict[int, OrderDomain] = {
            v.id: OrderDomain(
                weight=v.weight,
                span=self.span,
                s=[self.get_var(("G", v.id, c))
                   for c in range(v.weight + 1, self.span + 1)],
            )
            for v in self.graph.get_vertices()
        }

    # ---------------------------------------------------------------- vertices
    def encode_vertex_constraint(self) -> list[list[int]]:
        """Tính đơn điệu: G_{c+1} -> G_c."""
        clauses: list[list[int]] = []
        for vid, d in self.domains.items():
            if self.span < d.weight:
                raise ValueError(
                    f"horizon {self.span} < weight {d.weight} of vertex {vid}"
                )
            clauses.extend([-high, low] for low, high in zip(d.s, d.s[1:]))
        return clauses

    # ---------------------------------------------------------------- edges
    def encode_distance_constraint(self) -> list[list[int]]:
        clauses, edges = split_reflection_edge(
            unique_edges(self.graph), self.domains, self.break_reflection
        )

        forbidden = self._forbidden_intervals(edges)
        for vid, intervals in forbidden.items():
            d = self.domains[vid]
            clauses.extend(
                make_clause(-d.ge(lo), d.ge(hi + 1)) for lo, hi in intervals
            )

        for a, b, e in edges:
            clauses.extend(self._either_order(a, b, e, forbidden))
        return clauses

    def _forbidden_intervals(self, edges) -> dict[int, list[Interval]]:
        """Nhãn mà đỉnh kia không còn chỗ đặt cả phía trước lẫn phía sau."""
        raw: dict[int, list[Interval]] = {}
        for a, b, e in edges:
            for r, o in ((a, b), (b, a)):
                wr, wo = self.domains[r].weight, self.domains[o].weight
                lo = max(self.span - e - wo + 1, wr)
                hi = min(e + wr + wo - 1, self.span)
                if lo <= hi:
                    raw.setdefault(r, []).append((lo, hi))
        return {vid: _merge(intervals) for vid, intervals in raw.items()}

    def _either_order(self, a, b, e, forbidden) -> list[list[int]]:
        # r là đỉnh weight lớn hơn (hòa thì lấy b)
        r, o = (a, b) if self.domains[a].weight > self.domains[b].weight else (b, a)
        dr, do = self.domains[r], self.domains[o]
        skip = forbidden.get(r, [])
        return [
            make_clause(
                -dr.ge(c),                  # end_r < c
                dr.ge(c + 1),               # end_r > c
                do.ge(c + e + do.weight),   # o đứng sau r
                do.le(c - e - dr.weight),   # o đứng trước r
            )
            for c in dr.labels()
            if not any(lo <= c <= hi for lo, hi in skip)
        ]

    # ---------------------------------------------------------------- symmetry
    def encode_symmetry_breaking(self) -> list[list[int]]:
        """Ít nhất một đỉnh có end = w(v)."""
        if not self.break_translation or not self.domains:
            return []
        clause = make_clause(*(d.le(d.weight) for d in self.domains.values()))
        return [] if clause is None else [clause]

    # ---------------------------------------------------------------- incremental
    def span_assumptions(self, k: int) -> list[int] | None:
        """Literal ép span <= k; None nếu chắc chắn UNSAT."""
        if k >= self.span:
            return []
        if any(k < d.weight for d in self.domains.values()):
            return None
        return [d.le(k) for d in self.domains.values()]

    # ---------------------------------------------------------------- output
    def decode_ends(self, model: set[int]) -> dict[int, int]:
        return {
            vid: d.weight + sum(lit in model for lit in d.s)
            for vid, d in self.domains.items()
        }

    def le(self, vertex_id: int, label: int) -> int:
        lit = self.domains[vertex_id].le(label)
        if not isinstance(lit, int):
            raise ValueError(f"le(v={vertex_id}, {label}) là hằng, không phải biến")
        return lit