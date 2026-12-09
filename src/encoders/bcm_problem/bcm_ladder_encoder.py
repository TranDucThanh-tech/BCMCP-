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


def _covered(intervals: list[Interval], lo: int, hi: int) -> bool:
    return any(a <= lo and hi <= b for a, b in intervals)


@BCMEncoderFactory.register("ladder")
class BCMLadderEncoder(BCMEncoder):
    """Ladder encoding chỉ dùng biến S_{v,c} = [end_v >= c].

    Với cạnh (u, v, e) và mọi s, không được đồng thời có
        end_u ∈ [s, s+e+w_u-1]  và  end_v ∈ [s, s+e+w_v-1].
    Giả định w >= 1 và e >= 0.
    """

    def __init__(
        self,
        bcm_problem: BCMProblem,
        break_translation: bool = False,
        break_reflection: bool = False,
    ):
        super().__init__(bcm_problem, break_translation, break_reflection)
        self.graph = bcm_problem.get_graph()
        self.span = bcm_problem.get_span()  # horizon = UB
        self.domains: dict[int, OrderDomain] = {
            v.id: OrderDomain(
                weight=v.weight,
                span=self.span,
                s=[self.get_var(("S", v.id, c))
                   for c in range(v.weight + 1, self.span + 1)],
            )
            for v in self.graph.get_vertices()
        }

    # ---------------------------------------------------------------- vertices
    def encode_vertex_constraint(self) -> list[list[int]]:
        """Chuỗi ladder: S_{c+1} -> S_c."""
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
            clauses.extend(self._window_clauses(a, b, e, forbidden))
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

    def _window_clauses(self, a, b, e, forbidden) -> list[list[int]]:
        da, db = self.domains[a], self.domains[b]
        fa, fb = forbidden.get(a, []), forbidden.get(b, [])
        clauses: list[list[int]] = []
        for s in range(min(da.weight, db.weight), self.span + 1):
            la, ha = max(s, da.weight), min(s + e + da.weight - 1, self.span)
            lb, hb = max(s, db.weight), min(s + e + db.weight - 1, self.span)

            # cửa sổ đã bị cấm sẵn ở một đỉnh thì không cần mệnh đề
            if not (_covered(fa, la, ha) or _covered(fb, lb, hb)):
                clauses.append(
                    make_clause(
                        -da.ge(la), da.ge(ha + 1),   # end_a ngoài cửa sổ
                        -db.ge(lb), db.ge(hb + 1),   # end_b ngoài cửa sổ
                    )
                )
            # cả hai cửa sổ chạm span: các s sau đều thừa
            if ha == self.span and hb == self.span:
                break
        return clauses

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