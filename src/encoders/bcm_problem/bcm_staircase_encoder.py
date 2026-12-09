from dataclasses import dataclass
from itertools import combinations

from src.bcm.bcm_problem import BCMProblem
from src.encoders.bcm_problem.bcm_encoder import BCMEncoder
from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory
from src.encoders.bcm_problem.order_common import (
    OrderDomain,
    split_reflection_edge,
    unique_edges,
)


@dataclass(frozen=True)
class VertexDomain(OrderDomain):
    """OrderDomain có thêm biến X cho từng nhãn."""

    x: list[int]  # x[i]: end == weight + i

    def eq(self, label: int) -> int:
        return self.x[label - self.weight]


def _or_def(r: int, a: int, b: int) -> list[list[int]]:
    """r <-> (a ∨ b)."""
    return [[-a, r], [-b, r], [-r, a, b]]


@BCMEncoderFactory.register("staircase")
class BCMStaircaseEncoder(BCMEncoder):
    """Staircase encoding cho BCM.

    Vị trí p = end - w + 1 chạy trong 1..n, chia thành các khối rộng k.
    Trong mỗi khối [bs, be]:
        Suf(p) = OR x[p..be],  Pre(p) = OR x[bs..p]
    Với cạnh (u, v, e) và mọi s, không được đồng thời có
        end_u ∈ [s, s+e+w_u-1]  và  end_v ∈ [s, s+e+w_v-1].
    Biến S_{v,c} = [end_v >= c] được nối với x để ràng buộc thứ tự.
    Giả định w >= 1 và e >= 0.

    break_translation: ít nhất một đỉnh có end = w(v).
    break_reflection : trên cạnh nặng nhất chỉ cho phép "a trước b".
    incremental_mode : ép span <= k bằng biến S ("order") hoặc biến X ("x").
    width            : "fixed" dùng chung độ rộng khối, "vary" tính riêng từng đỉnh.
    """

    INCREMENTAL_MODES = ("order", "x")
    WIDTHS = ("fixed", "vary")

    def __init__(
        self,
        bcm_problem: BCMProblem,
        break_translation: bool = False,
        break_reflection: bool = False,
        incremental_mode: str = "order",
        width: str = "fixed",
    ):
        super().__init__(bcm_problem, break_translation, break_reflection)
        if incremental_mode not in self.INCREMENTAL_MODES:
            raise ValueError(
                f"incremental_mode phải thuộc {self.INCREMENTAL_MODES}, "
                f"nhận {incremental_mode!r}"
            )
        if width not in self.WIDTHS:
            raise ValueError(f"width phải thuộc {self.WIDTHS}, nhận {width!r}")
        self.incremental_mode = incremental_mode
        self.width = width
        self.graph = bcm_problem.get_graph()
        self.span = bcm_problem.get_span()  # horizon = UB
        self.domains: dict[int, VertexDomain] = {
            v.id: self._make_domain(v.id, v.weight)
            for v in self.graph.get_vertices()
        }
        self.k: dict[int, int] = self._compute_block_widths()

    # ---------------------------------------------------------------- setup
    def _make_domain(self, vid: int, weight: int) -> VertexDomain:
        if self.span < weight:
            raise ValueError(f"horizon {self.span} < weight {weight} of vertex {vid}")
        x = [self.get_var(("X", vid, p)) for p in range(1, self.span - weight + 2)]
        s = [self.get_var(("S", vid, c)) for c in range(weight + 1, self.span)]
        if self.span > weight:
            s.append(x[-1])  # [end >= span] chính là [end = span]
        return VertexDomain(weight=weight, span=self.span, s=s, x=x)

    def _compute_block_widths(self) -> dict[int, int]:
        """k_v >= e + w_v với mọi cạnh kề v; đỉnh cô lập dùng một khối."""
        need = {vid: 0 for vid in self.domains}
        for a, b, e in unique_edges(self.graph):
            for vid in (a, b):
                need[vid] = max(need[vid], e + self.domains[vid].weight)
        widest = max(need.values(), default=1)

        widths: dict[int, int] = {}
        for vid, d in self.domains.items():
            n = len(d.x)
            if need[vid] == 0:
                widths[vid] = n
            else:
                widths[vid] = min(widest if self.width == "fixed" else need[vid], n)
        return widths

    # ---------------------------------------------------------------- blocks
    def _blocks(self, vid: int) -> list[tuple[int, int]]:
        n, k = len(self.domains[vid].x), self.k[vid]
        return [(bs, min(bs + k - 1, n)) for bs in range(1, n + 1, k)]

    def _range_var(self, vid: int, lo: int, hi: int) -> int:
        """Biến cho OR x[lo..hi] (theo vị trí)."""
        if lo == hi:
            return self.domains[vid].x[lo - 1]
        return self.get_var(("R", vid, lo, hi))

    def _encode_block(self, vid: int, bs: int, be: int) -> list[list[int]]:
        """Định nghĩa Suf, Pre và at-most-one trong một khối."""
        x = self.domains[vid].x
        clauses: list[list[int]] = []

        for p in range(be - 1, bs - 1, -1):  # hậu tố + AMO
            x_p, suf_next = x[p - 1], self._range_var(vid, p + 1, be)
            clauses.extend(_or_def(self._range_var(vid, p, be), x_p, suf_next))
            clauses.append([-x_p, -suf_next])

        for p in range(bs + 1, be):  # tiền tố
            clauses.extend(
                _or_def(
                    self._range_var(vid, bs, p),
                    self._range_var(vid, bs, p - 1),
                    x[p - 1],
                )
            )

        for p in range(bs + 1, be):  # B <-> Pre(p) ∨ Suf(p+1), loại trừ nhau
            block = self._range_var(vid, bs, be)
            left = self._range_var(vid, bs, p)
            right = self._range_var(vid, p + 1, be)
            clauses.append([-left, -right])
            clauses.extend(_or_def(block, left, right))
        return clauses

    def _exactly_one(self, vid: int, lits: list[int]) -> list[list[int]]:
        """Pairwise nếu ít biến, sequential counter nếu nhiều."""
        clauses = [list(lits)]
        if len(lits) <= 4:
            clauses.extend([-a, -b] for a, b in combinations(lits, 2))
            return clauses

        s = [self.get_var(("EO", vid, i)) for i in range(len(lits) - 1)]
        clauses.append([-lits[0], s[0]])
        for i in range(1, len(lits) - 1):
            clauses.append([-lits[i], s[i]])
            clauses.append([-s[i - 1], s[i]])
            clauses.append([-lits[i], -s[i - 1]])
        clauses.append([-lits[-1], -s[-1]])
        return clauses

    def _link_order_variables(self, d: VertexDomain) -> list[list[int]]:
        """S_c <-> x_c ∨ S_{c+1}."""
        clauses: list[list[int]] = []
        for c in range(self.span - 1, d.weight, -1):
            clauses.extend(_or_def(d.ge(c), d.eq(c), d.ge(c + 1)))
        return clauses

    # ---------------------------------------------------------------- vertices
    def encode_vertex_constraint(self) -> list[list[int]]:
        """Mỗi đỉnh có đúng một thời điểm kết thúc."""
        clauses: list[list[int]] = []
        for vid, d in self.domains.items():
            block_vars: list[int] = []
            for bs, be in self._blocks(vid):
                clauses.extend(self._encode_block(vid, bs, be))
                block_vars.append(self._range_var(vid, bs, be))
            clauses.extend(self._exactly_one(vid, block_vars))
            clauses.extend(self._link_order_variables(d))
        return clauses

    # ---------------------------------------------------------------- edges
    def encode_distance_constraint(self) -> list[list[int]]:
        clauses, edges = split_reflection_edge(
            unique_edges(self.graph), self.domains, self.break_reflection
        )

        for vid, labels in self._pruned_labels(edges).items():
            clauses.extend([-self.domains[vid].eq(c)] for c in sorted(labels))

        defined: set[tuple[int, int, int]] = set()  # các biến D đã định nghĩa
        for u, v, e in edges:
            wu, wv = self.domains[u].weight, self.domains[v].weight
            for s in range(min(wu, wv), self.span + 1):
                pieces_u = self._window(u, s, s + e + wu - 1, defined, clauses)
                pieces_v = self._window(v, s, s + e + wv - 1, defined, clauses)
                clauses.extend([-a, -b] for a in pieces_u for b in pieces_v)
        return clauses

    def _pruned_labels(self, edges) -> dict[int, set[int]]:
        """Nhãn mà đỉnh kia không còn chỗ đặt cả phía trước lẫn phía sau."""
        pruned: dict[int, set[int]] = {}
        for a, b, e in edges:
            for u, v in ((a, b), (b, a)):
                du, dv = self.domains[u], self.domains[v]
                bad = [
                    c for c in du.labels()
                    if c + e + dv.weight > self.span
                    and c - e - du.weight < dv.weight
                ]
                if bad:
                    pruned.setdefault(u, set()).update(bad)
        return pruned

    def _window(self, vid, start, end, defined, out) -> list[int]:
        """Các literal mà OR của chúng là [end_v ∈ [start, end]].
        Mệnh đề định nghĩa biến phụ (nếu có) được thêm vào out."""
        d = self.domains[vid]
        cur = max(start, d.weight) - d.weight + 1
        last = min(end, self.span) - d.weight + 1
        pieces: list[int] = []
        while cur <= last:
            k = self.k[vid]
            bs = (cur - 1) // k * k + 1
            be = min(bs + k - 1, len(d.x))
            top = min(last, be)
            pieces.append(self._piece(vid, cur, top, bs, be, defined, out))
            cur = top + 1
        return pieces

    def _piece(self, vid, lo, hi, bs, be, defined, out) -> int:
        """Literal cho đoạn vị trí [lo, hi] nằm trong khối [bs, be]."""
        if lo == bs:  # tiền tố
            return self._range_var(vid, bs, hi)
        if hi == be:  # hậu tố
            return self._range_var(vid, lo, be)

        # giữa khối: D <-> Suf(lo) ∧ ¬Suf(hi+1)
        diff = self.get_var(("D", vid, lo, hi))
        if (vid, lo, hi) not in defined:
            defined.add((vid, lo, hi))
            a = self._range_var(vid, lo, be)
            b = self._range_var(vid, hi + 1, be)
            out.extend([[-a, b, diff], [-diff, a], [-diff, -b]])
        return diff

    # ---------------------------------------------------------------- symmetry
    def encode_symmetry_breaking(self) -> list[list[int]]:
        """Ít nhất một đỉnh có end = w(v)."""
        if not self.break_translation or not self.domains:
            return []
        return [[d.x[0] for d in self.domains.values()]]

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
        ends: dict[int, int] = {}
        for vid, d in self.domains.items():
            end = next((c for c in d.labels() if d.eq(c) in model), None)
            if end is None:
                raise RuntimeError(f"Đỉnh {vid} không có nhãn nào trong model")
            ends[vid] = end
        return ends

    def le(self, vertex_id: int, label: int) -> int:
        lit = self.domains[vertex_id].le(label)
        if not isinstance(lit, int):
            raise ValueError(f"le(v={vertex_id}, {label}) là hằng, không phải biến")
        return lit