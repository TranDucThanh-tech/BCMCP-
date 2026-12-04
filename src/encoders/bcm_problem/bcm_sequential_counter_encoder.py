from src.bcm.bcm_problem import BCMProblem
from src.encoders.bcm_problem.bcm_encoder import BCMEncoder
from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory
from src.encoders.cardinality.sequential_counter_encoder import SequentialCounterEncoder
from src.graph.vertex import Vertex


@BCMEncoderFactory.register("sequential_counter")
class BCMSequentialCounterEncoder(BCMEncoder):
    """Sequential counter (prefix) cho BCM.

    - Đỉnh v có độ dài w(v); nhãn là thời điểm KẾT THÚC c ∈ [w(v), span]
      (đoạn chiếm là [c-w+1, c]).
    - X[v, c]  : đỉnh v kết thúc tại c.
    - P[v, i]  : label(v) <= w + i, i = 0 .. len(prefix)-1
                 (nếu prefix có phần tử ứng với label = span thì đó là hằng True,
                  không dùng làm biến trong ràng buộc).
    - le(v, c) : 'label(v) <= c' = P[v, c - w], hợp lệ với w <= c <= span-1.
    - ge(v, l) : 'label(v) >= l' = NOT le(v, l-1), hợp lệ với w+1 <= l <= span.
    - Cạnh (u,v,e): hai đoạn cách nhau ít nhất e:
        end_o >= end_r + e + w_o   hoặc   end_r >= end_o + e + w_r.

    Phá đối xứng (hai cờ do lớp cha BCMEncoder lưu):
      - break_translation: ép ít nhất một đỉnh ở nhãn w(v).
      - break_reflection: trên cạnh nặng nhất (a, b, e) chỉ mã hóa MỘT chiều
        "a trước b" (mệnh đề 2 literal), gộp vào ràng buộc cạnh.

    Incremental (tham số incremental_mode):
      - "order": span <= k  <=>  le(v, k) với mọi v  (1 literal / đỉnh, mặc định).
      - "x"    : span <= k  <=>  ¬X[v, c] với mọi v, c = max(k+1, w) .. span
                 (dựa trên biến X + exactly-one, không cần biến prefix).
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
                f"incremental_mode phải thuộc {self.INCREMENTAL_MODES}, nhận {incremental_mode!r}"
            )
        self.incremental_mode = incremental_mode
        self.prefix: dict[int, list[int]] = {}
        self.cardinality_encoder = SequentialCounterEncoder(self.vm)
        self.graph = bcm_problem.get_graph()
        self.span = bcm_problem.get_span()  # horizon = UB
        self.weight: dict[int, int] = {
            v.id: v.weight for v in self.graph.get_vertices()
        }

    # ------------------------------------------------------------------ vertices
    def encode_vertex_constraint(self) -> list[list[int]]:
        """Require exactly one ending color for each vertex."""
        clauses: list[list[int]] = []

        for vertex in self.graph.get_vertices():
            if self.span < vertex.weight:
                raise ValueError(
                    f"horizon {self.span} < weight {vertex.weight} of vertex {vertex.id}"
                )

            keys = [("X", vertex.id, c) for c in range(vertex.weight, self.span + 1)]
            vertex_clauses, prefix = (
                self.cardinality_encoder.encode_exactly_one_with_prefix(keys)
            )
            clauses.extend(vertex_clauses)
            self.prefix[vertex.id] = prefix

        return clauses

    # ------------------------------------------------------------------ edges
    def _unique_edges(self) -> list[tuple[int, int, int]]:
        """Gộp cạnh trùng / hai chiều (u,v) và (v,u), giữ trọng số lớn nhất.
        Bỏ self-loop."""
        best: dict[tuple[int, int], int] = {}
        for edge in self.graph.get_edges():
            if edge.u.id == edge.v.id:
                continue
            key = (min(edge.u.id, edge.v.id), max(edge.u.id, edge.v.id))
            best[key] = max(best.get(key, edge.weight), edge.weight)
        return [(a, b, w) for (a, b), w in best.items()]

    def _symmetry_edge_index(self, edges: list[tuple[int, int, int]]) -> int | None:
        """Chỉ số của cạnh nặng nhất (e + w_a + w_b lớn nhất) trong `edges`,
        hoặc None nếu không dùng phá đối xứng phản chiếu / không có cạnh.
        Tất định: cùng `edges` thì cùng kết quả (hòa thì lấy cạnh đầu tiên)."""
        if not self.break_reflection or not edges:
            return None
        return max(
            range(len(edges)),
            key=lambda i: (
                edges[i][2] + self.weight[edges[i][0]] + self.weight[edges[i][1]]
            ),
        )

    def _forbidden_labels(self, edges) -> dict[int, set[int]]:
        """Thu hẹp miền: nhãn l của r (cạnh e, đỉnh kia có weight w_o) chỉ khả thi nếu
        l <= span - e - w_o   (o đặt sau r)   hoặc   l >= e + w_r + w_o   (o đặt trước r).
        Cấm các l nằm giữa: [span - e - w_o + 1, e + w_r + w_o - 1]."""
        span = self.span
        forbidden: dict[int, set[int]] = {}
        for a, b, e in edges:
            for r, o in ((a, b), (b, a)):
                wr, wo = self.weight[r], self.weight[o]
                lo = max(span - e - wo + 1, wr)
                hi = min(e + wr + wo - 1, span)
                if lo <= hi:
                    forbidden.setdefault(r, set()).update(range(lo, hi + 1))
        return forbidden

    def encode_distance_constraint(self) -> list[list[int]]:
        """end_o >= end_r + d_ro  hoặc  end_o <= end_r - d_or, với mọi cạnh.

        X_{r,l} -> ¬le(o, l+d_ro-1) ∨ le(o, l-d_or)
        Ràng buộc đối xứng nên chỉ cần viết một chiều.

        Nếu break_reflection: cạnh nặng nhất chỉ mã hóa "a trước b" qua
        `_before_clauses`, không đi qua nhánh dùng X ở trên.
        """
        if not self.prefix:
            raise RuntimeError(
                "gọi encode_vertex_constraint() trước encode_distance_constraint()"
            )

        span = self.span
        clauses: list[list[int]] = []
        edges = self._unique_edges()

        # Cạnh nặng nhất: chỉ mã hóa một chiều "a trước b" (phá đối xứng phản chiếu)
        sym_idx = self._symmetry_edge_index(edges)
        if sym_idx is not None:
            a, b, e = edges[sym_idx]
            clauses.extend(
                self._before_clauses(a, b, e)
            )  # [] trong list nghĩa là UNSAT

        rest = [x for i, x in enumerate(edges) if i != sym_idx]
        forbidden = self._forbidden_labels(rest)

        for vid, labels in forbidden.items():
            for label in sorted(labels):
                clauses.append([-self.get_var(("X", vid, label))])

        for a, b, e in rest:
            # Chọn reference là đỉnh weight lớn hơn (giữ nguyên quy ước cũ).
            if self.weight[a] > self.weight[b]:
                r, o = a, b
            else:
                r, o = b, a
            wr, wo = self.weight[r], self.weight[o]
            d_ro = e + wo
            d_or = e + wr
            f_r = forbidden.get(r, set())

            for label in range(wr, span + 1):
                if label in f_r:
                    continue  # đã bị unit clause cấm
                clause = [-self.get_var(("X", r, label))]
                upper = label + d_ro - 1
                lower = label - d_or
                if upper < span:  # P(o, upper) còn là biến
                    clause.append(-self._le(o, upper))
                if lower >= wo:  # dưới weight thì là False
                    clause.append(self._le(o, lower))
                clauses.append(clause)

        return clauses

    # ------------------------------------------------------------------ symmetry
    def _ge_or_const(self, vertex_id: int, label: int):
        """[nhãn >= label]: True / False nếu là hằng, ngược lại là literal.
        Lưu ý: luôn so sánh bằng `is True` / `is False` (vì 1 == True trong Python)."""
        if label <= self.weight[vertex_id]:
            return True
        if label > self.span:
            return False
        return self._ge(vertex_id, label)

    def _before_clauses(self, a: int, b: int, e: int) -> list[list[int]]:
        """a đứng trước b:  end_b >= end_a + d,  d = e + w_b.

        Tương đương với mọi t:  end_a >= t - d  ->  end_b >= t,
        tức mệnh đề (¬[a >= t-d] ∨ [b >= t]); t = w_b+1 .. span+1.
        Mệnh đề rỗng [] trong kết quả nghĩa là UNSAT.
        """
        d = e + self.weight[b]
        out: list[list[int]] = []
        for t in range(self.weight[b] + 1, self.span + 2):
            la = self._ge_or_const(a, t - d)
            lb = self._ge_or_const(b, t)
            if la is False or lb is True:
                continue  # mệnh đề luôn đúng
            clause: list[int] = []
            if la is not True:
                clause.append(-la)
            if lb is not False:
                clause.append(lb)
            out.append(clause)
        return out

    def encode_symmetry_breaking(self) -> list[list[int]]:
        """Phá đối xứng tịnh tiến (giả định đồ thị liên thông): ít nhất một đỉnh
        có nhãn = w(v). Chỉ hoạt động khi `break_translation=True`.

        Phá đối xứng phản chiếu đã được gộp vào `encode_distance_constraint`
        (cạnh nặng nhất chỉ mã hóa chiều a trước b, không phụ thuộc span nên
        đúng với mọi k trong span_assumptions). Ràng buộc "anchor end <= (span+w)/2"
        cũ bị bỏ vì hai kiểu phá phản chiếu khác nhau không được dùng chung.
        """
        if not self.break_translation:
            return []

        vertices = self.graph.get_vertices()
        if not vertices:
            return []

        return [[self.get_var(("X", v.id, v.weight)) for v in vertices]]

    # ------------------------------------------------------------------ incremental
    def span_assumptions(self, k: int) -> list[int] | None:
        """Literal ép span <= k. Trả None nếu k chắc chắn UNSAT.

        incremental_mode = "order": le(v, k) với mọi v.
        incremental_mode = "x"    : ¬X[v, c] với mọi v, c = max(k+1, w) .. span.
        """
        if k >= self.span:
            return []  # không cần ràng buộc thêm

        lits: list[int] = []
        for vertex in self.graph.get_vertices():
            if k < vertex.weight:
                return None  # đỉnh này không thể kết thúc <= k
            if self.incremental_mode == "order":
                lits.append(self._le(vertex.id, k))
            else:
                for c in range(k + 1, self.span + 1):  # k >= w nên c > w
                    lits.append(-self.get_var(("X", vertex.id, c)))
        return lits

    def decode_ends(self, model: set[int]) -> dict[int, int]:
        """Decode true assignment variables into vertex ending colors."""
        ends: dict[int, int] = {}
        for vertex in self.graph.get_vertices():
            for c in range(vertex.weight, self.span + 1):
                if self.get_var(("X", vertex.id, c)) in model:
                    ends[vertex.id] = c
                    break
        return ends

    # ------------------------------------------------------------------ helpers
    def _le(self, vertex_id: int, label: int) -> int:
        """Literal cho 'label(v) <= label' = P[v, label - w],
        hợp lệ với w <= label <= span-1 (ngoài khoảng là hằng True/False)."""
        w = self.weight[vertex_id]
        prefix = self.prefix[vertex_id]
        index = label - w
        if not (w <= label <= self.span - 1 and index < len(prefix)):
            raise ValueError(
                f"le(v={vertex_id}, {label}) không phải biến: nhãn hợp lệ {w}..{self.span - 1} "
                f"(ngoài khoảng này là hằng True/False, cần xử lý ở nơi gọi)"
            )
        return prefix[index]

    def _ge(self, vertex_id: int, label: int) -> int:
        """Literal cho 'label(v) >= label' = NOT le(v, label-1),
        hợp lệ với w+1 <= label <= span."""
        w = self.weight[vertex_id]
        if not w + 1 <= label <= self.span:
            raise ValueError(
                f"ge(v={vertex_id}, {label}) không phải biến: nhãn hợp lệ {w + 1}..{self.span}"
            )
        return -self._le(vertex_id, label - 1)

    def le(self, vertex: Vertex, label: int) -> int:
        """Return the literal representing that a vertex ends by a label."""
        return self._le(vertex.id, label)
