from src.bcm.bcm_problem import BCMProblem
from src.encoders.bcm_problem.bcm_encoder import BCMEncoder
from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory


@BCMEncoderFactory.register("ladder")
class BCMLadderEncoder(BCMEncoder):
    """Ladder encoding thuần cho BCM, chỉ dùng biến S_{v,c} = [nhãn của v >= c],
    c = w(v)+1 .. span (S_w luôn True, S_{span+1} luôn False).

    Nhãn là thời điểm KẾT THÚC c ∈ [w(v), span].
    Ràng buộc đỉnh: S_{v,c+1} -> S_{v,c}. Nhãn của v = w + số biến S_{v,c} đúng.

    Cạnh (u,v,e): xung đột khi -(e+w_u) < end_v - end_u < e + w_v.
    Với mọi điểm bắt đầu s, hai nhãn không được đồng thời nằm trong
        end_u ∈ [s, s+e+w_u-1]  và  end_v ∈ [s, s+e+w_v-1].
    Họ cửa sổ này phủ đúng tập xung đột (s = min(end_u, end_v)).
    Giả định w >= 1 và e >= 0.

    Phá đối xứng phản chiếu được gộp vào ràng buộc cạnh: trên cạnh nặng nhất
    (a, b, e) chỉ mã hóa MỘT chiều "a trước b" (mệnh đề 2 literal), thay cho
    mã hóa đầy đủ hai chiều. Các cạnh còn lại mã hóa như thường.
    """

    def __init__(
        self,
        bcm_problem: BCMProblem,
        break_translation: bool = False,
        break_reflection: bool = False,
    ):
        # Hai cờ phá đối xứng được lớp cha BCMEncoder lưu (self.break_translation,
        # self.break_reflection):
        #  - break_translation: ép ít nhất một đỉnh ở nhãn w(v).
        #  - break_reflection: cạnh nặng nhất chỉ mã hóa một chiều "a trước b".
        super().__init__(bcm_problem, break_translation, break_reflection)
        self.graph = bcm_problem.get_graph()
        self.span = bcm_problem.get_span()  # horizon = UB
        self.weight: dict[int, int] = {
            v.id: v.weight for v in self.graph.get_vertices()
        }

    # ------------------------------------------------------------------ vertices
    def encode_vertex_constraint(self) -> list[list[int]]:
        """Chuỗi ladder: S_{v,c+1} -> S_{v,c}, c = w+1 .. span-1."""
        clauses: list[list[int]] = []
        for vertex in self.graph.get_vertices():
            if self.span < vertex.weight:
                raise ValueError(
                    f"horizon {self.span} < weight {vertex.weight} of vertex {vertex.id}"
                )
            for c in range(vertex.weight + 1, self.span):
                clauses.append([-self.ge(vertex.id, c + 1), self.ge(vertex.id, c)])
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

    def _forbidden_intervals(self, edges) -> dict[int, list[tuple[int, int]]]:
        """Thu hẹp miền: nhãn l của r chỉ khả thi nếu
        l <= span - e - w_o  hoặc  l >= e + w_r + w_o.
        Cấm [span - e - w_o + 1, e + w_r + w_o - 1]; gộp các đoạn của cùng đỉnh."""
        span = self.span
        raw: dict[int, list[tuple[int, int]]] = {}
        for a, b, e in edges:
            for r, o in ((a, b), (b, a)):
                wr, wo = self.weight[r], self.weight[o]
                lo = max(span - e - wo + 1, wr)
                hi = min(e + wr + wo - 1, span)
                if lo <= hi:
                    raw.setdefault(r, []).append((lo, hi))

        merged: dict[int, list[tuple[int, int]]] = {}
        for vid, ivs in raw.items():
            ivs.sort()
            out = [ivs[0]]
            for lo, hi in ivs[1:]:
                if lo <= out[-1][1] + 1:
                    out[-1] = (out[-1][0], max(out[-1][1], hi))
                else:
                    out.append((lo, hi))
            merged[vid] = out
        return merged

    # ------------------------------------------------------------------ edges
    @staticmethod
    def _covered(ivs: list[tuple[int, int]], lo: int, hi: int) -> bool:
        return any(a <= lo and hi <= b for a, b in ivs)

    def encode_distance_constraint(self) -> list[list[int]]:
        """Encode separation constraints for every edge."""
        clauses: list[list[int]] = []
        span = self.span
        edges = self._unique_edges()

        sym_idx = self._symmetry_edge_index(edges)
        if sym_idx is not None:
            a, b, e = edges[sym_idx]
            clauses.extend(self._before_clauses(a, b, e))  # [] nghĩa là UNSAT

        rest = [x for i, x in enumerate(edges) if i != sym_idx]

        forbidden = self._forbidden_intervals(rest)
        for vid, ivs in forbidden.items():
            for lo, hi in ivs:
                clause = self.window_clause(vid, lo, hi)
                if clause is not None:
                    clauses.append(clause)

        for u, v, e in rest:
            wu, wv = self.weight[u], self.weight[v]
            fu, fv = forbidden.get(u, []), forbidden.get(v, [])
            for s in range(min(wu, wv), span + 1):
                lu, hu = max(s, wu), min(s + e + wu - 1, span)
                lv, hv = max(s, wv), min(s + e + wv - 1, span)
                if lu > hu or lv > hv:
                    continue

                # cả hai cửa sổ đã chạm span: cửa sổ s+1 ⊂ cửa sổ s, nên
                # mệnh đề s suy ra mọi mệnh đề s' > s qua ladder.
                tail = hu == span and hv == span

                if not (self._covered(fu, lu, hu) or self._covered(fv, lv, hv)):
                    c1 = self.window_clause(u, s, s + e + wu - 1)
                    c2 = self.window_clause(v, s, s + e + wv - 1)
                    if c1 is not None and c2 is not None:
                        clauses.append(c1 + c2)

                if tail:
                    break  # các s sau đều thừa
        return clauses

    # ------------------------------------------------------------------ symmetry
    def _ge_or_const(self, vertex_id: int, label: int):
        """[nhãn >= label]: True / False nếu là hằng, ngược lại là literal.
        Lưu ý: luôn so sánh bằng `is True` / `is False` (vì 1 == True trong Python)."""
        if label <= self.weight[vertex_id]:
            return True
        if label > self.span:
            return False
        return self.ge(vertex_id, label)

    def _before_clauses(self, a: int, b: int, e: int) -> list[list[int]]:
        """a đứng trước b:  end_b >= end_a + d,  d = e + w_b.

        Tương đương với mọi t:  end_a >= t - d  ->  end_b >= t,
        tức mệnh đề (¬S_{a,t-d} ∨ S_{b,t}); t = w_b+1 .. span+1.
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
        ở nhãn w(v). Chỉ hoạt động khi `break_translation=True`.

        Phá đối xứng phản chiếu end'_v = k - end_v + w_v đã được gộp vào
        `encode_distance_constraint` (cạnh nặng nhất chỉ mã hóa chiều a trước b,
        không phụ thuộc span nên đúng với mọi k khi giải incremental).
        Hai phép dùng chung được vì dịch trái không đổi thứ tự.
        """
        if not self.break_translation:
            return []

        vertices = self.graph.get_vertices()
        if not vertices:
            return []

        # nếu có đỉnh w = span thì mệnh đề luôn đúng, bỏ qua
        if all(v.weight < self.span for v in vertices):
            return [[self.le(v.id, v.weight) for v in vertices]]
        return []

    # ------------------------------------------------------------------ window
    def window_clause(
        self, vertex_id: int, start_label: int, end_label: int
    ) -> list[int] | None:
        """Mệnh đề cho ¬(nhãn của v ∈ [start, end]), cắt vào [w, span]. O(1).

        None : luôn đúng (cửa sổ rỗng sau khi cắt).
        []   : luôn sai (cửa sổ phủ hết miền của v).
        """
        w = self.weight[vertex_id]
        start, end = max(start_label, w), min(end_label, self.span)
        if start > end:
            return None

        clause = []
        if start > w:  # ¬S_start: nhãn < start
            clause.append(-self.ge(vertex_id, start))
        if end < self.span:  # S_{end+1}: nhãn > end
            clause.append(self.ge(vertex_id, end + 1))
        return clause

    # ------------------------------------------------------------------ incremental
    def span_assumptions(self, k: int) -> list[int] | None:
        """span <= k  <=>  mọi đỉnh có nhãn <= k."""
        if k >= self.span:
            return []

        lits: list[int] = []
        for vertex in self.graph.get_vertices():
            if k < vertex.weight:
                return None
            lits.append(self.le(vertex.id, k))
        return lits

    def decode_ends(self, model: set[int]) -> dict[int, int]:
        """Nhãn = w + số biến S_{v,c} đúng (chuỗi ladder đảm bảo S đơn điệu)."""
        return {
            v.id: v.weight
            + sum(
                1
                for c in range(v.weight + 1, self.span + 1)
                if self.ge(v.id, c) in model
            )
            for v in self.graph.get_vertices()
        }

    # ------------------------------------------------------------------ helpers
    def ge(self, vertex_id: int, label: int) -> int:
        """[nhãn >= label] = S_{v,label}, hợp lệ với w+1 <= label <= span."""
        w = self.weight[vertex_id]
        if not w + 1 <= label <= self.span:
            raise ValueError(
                f"S_(v={vertex_id},{label}) không phải biến (hợp lệ {w + 1}..{self.span})"
            )
        return self.get_var(("S", vertex_id, label))

    def le(self, vertex_id: int, label: int) -> int:
        """[nhãn <= label] = ¬S_{v,label+1}, hợp lệ với w <= label <= span-1."""
        return -self.ge(vertex_id, label + 1)
