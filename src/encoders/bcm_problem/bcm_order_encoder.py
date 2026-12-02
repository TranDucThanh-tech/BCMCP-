from src.bcm.bcm_problem import BCMProblem
from src.encoders.bcm_problem.bcm_encoder import BCMEncoder
from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory


@BCMEncoderFactory.register("order")
class BCMOrderOnlyEncoder(BCMEncoder):
    """Order encoding (>=) chỉ dùng biến G, không có biến X và không có biến phụ.

    - Đỉnh v có độ dài w(v); nhãn là thời điểm KẾT THÚC c ∈ [w(v), span].
    - G[v, i] : label(v) >= i, i = w+1 .. span
                (G_w luôn True, G_{span+1} luôn False nên không tạo biến)
    - ge(v, i): [label >= i] = G[v, i], hợp lệ với w+1 <= i <= span.
    - le(v, c): [label <= c] = ¬G[v, c+1], hợp lệ với w <= c <= span-1.
    - X_{v,l} được thay bằng G_{v,l} ∧ ¬G_{v,l+1}.
    - Cạnh (u,v,e): hai đoạn cách nhau ít nhất e:
        end_o >= end_r + e + w_o   hoặc   end_r >= end_o + e + w_r.
    Giả định w >= 1 và e >= 0.

    Phá đối xứng (hai cờ do lớp cha BCMEncoder lưu):
      - break_translation: ép ít nhất một đỉnh ở nhãn w(v).
      - break_reflection: trên cạnh nặng nhất (a, b, e) chỉ mã hóa MỘT chiều
        "a trước b" (mệnh đề 2 literal) thay cho mã hóa đầy đủ hai chiều;
        gộp thẳng vào ràng buộc cạnh. Các cạnh còn lại mã hóa như thường.
    """

    def __init__(
        self,
        bcm_problem: BCMProblem,
        break_translation: bool = True,
        break_reflection: bool = True,
    ):
        super().__init__(bcm_problem, break_translation, break_reflection)
        self.graph = bcm_problem.get_graph()
        self.span = bcm_problem.get_span()          # horizon = UB
        self.weight: dict[int, int] = {v.id: v.weight for v in self.graph.get_vertices()}

    # ------------------------------------------------------------------ vertices
    def encode_vertex_constraint(self) -> list[list[int]]:
        """Tính đơn điệu: G_{v,c+1} -> G_{v,c}, c = w+1 .. span-1."""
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
            key=lambda i: edges[i][2] + self.weight[edges[i][0]] + self.weight[edges[i][1]],
        )

    def _forbidden_intervals(self, edges) -> dict[int, list[tuple[int, int]]]:
        """Thu hẹp miền: nhãn l của r (cạnh e, đỉnh kia có weight w_o) chỉ khả thi nếu
        l <= span - e - w_o   (o đặt sau r)   hoặc   l >= e + w_r + w_o   (o đặt trước r).
        Cấm [span - e - w_o + 1, e + w_r + w_o - 1]. Các đoạn của cùng một đỉnh
        được gộp lại để dùng ít mệnh đề nhất."""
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
                if lo <= out[-1][1] + 1:                    # chồng hoặc kề nhau
                    out[-1] = (out[-1][0], max(out[-1][1], hi))
                else:
                    out.append((lo, hi))
            merged[vid] = out
        return merged

    def encode_distance_constraint(self) -> list[list[int]]:
        """end_o >= end_r + d_ro  hoặc  end_o <= end_r - d_or, với mọi cạnh.

        X_{r,l} -> G_{o,l+d_ro} ∨ ¬G_{o,l-d_or+1}
        với X_{r,l} = G_{r,l} ∧ ¬G_{r,l+1}:
            ¬G_{r,l} ∨ G_{r,l+1} ∨ G_{o,l+d_ro} ∨ ¬G_{o,l-d_or+1}
        Ràng buộc đối xứng nên chỉ cần viết một chiều.

        Nếu break_reflection: cạnh nặng nhất chỉ mã hóa "a trước b" qua
        `_before_clauses`, không đi qua nhánh bốn literal ở trên.
        """
        span = self.span
        clauses: list[list[int]] = []
        edges = self._unique_edges()

        # Cạnh nặng nhất: chỉ mã hóa một chiều "a trước b" (phá đối xứng phản chiếu)
        sym_idx = self._symmetry_edge_index(edges)
        if sym_idx is not None:
            a, b, e = edges[sym_idx]
            clauses.extend(self._before_clauses(a, b, e))    # [] trong list nghĩa là UNSAT

        rest = [x for i, x in enumerate(edges) if i != sym_idx]
        forbidden = self._forbidden_intervals(rest)

        # label ∉ [lo, hi]  =  ¬G_lo ∨ G_{hi+1}
        for vid, ivs in forbidden.items():
            w = self.weight[vid]
            for lo, hi in ivs:
                clause = []
                if lo > w:                  # ¬G_lo (G_w luôn True)
                    clause.append(-self.ge(vid, lo))
                if hi < span:               # G_{hi+1} (G_{span+1} luôn False)
                    clause.append(self.ge(vid, hi + 1))
                clauses.append(clause)      # [] nghĩa là UNSAT (cấm toàn bộ miền)

        for a, b, e in rest:
            # reference là đỉnh weight lớn hơn (giữ nguyên quy ước cũ)
            r, o = (a, b) if self.weight[a] > self.weight[b] else (b, a)
            wr, wo = self.weight[r], self.weight[o]
            d_ro = e + wo
            d_or = e + wr
            f_r = forbidden.get(r, [])

            for label in range(wr, span + 1):
                if any(lo <= label <= hi for lo, hi in f_r):
                    continue                                # đã bị cấm bởi miền
                clause = []
                if label > wr:                              # ¬G_{r,l}: G_{r,w} luôn True
                    clause.append(-self.ge(r, label))
                if label < span:                            # G_{r,l+1}: G_{r,span+1} luôn False
                    clause.append(self.ge(r, label + 1))
                t = label + d_ro
                if t <= span:                               # G_{o,l+d_ro}
                    clause.append(self.ge(o, t))
                s = label - d_or + 1
                if s > wo:                                  # ¬G_{o,s}: G_{o,<=w} luôn True
                    clause.append(-self.ge(o, s))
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
        return self.ge(vertex_id, label)

    def _before_clauses(self, a: int, b: int, e: int) -> list[list[int]]:
        """a đứng trước b:  end_b >= end_a + d,  d = e + w_b.

        Tương đương với mọi t:  end_a >= t - d  ->  end_b >= t,
        tức mệnh đề (¬G_{a,t-d} ∨ G_{b,t}); t = w_b+1 .. span+1.
        Mệnh đề rỗng [] trong kết quả nghĩa là UNSAT.
        """
        d = e + self.weight[b]
        out: list[list[int]] = []
        for t in range(self.weight[b] + 1, self.span + 2):
            la = self._ge_or_const(a, t - d)
            lb = self._ge_or_const(b, t)
            if la is False or lb is True:
                continue                              # mệnh đề luôn đúng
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

        Phá đối xứng phản chiếu đã được gộp vào `encode_distance_constraint`
        (cạnh nặng nhất chỉ mã hóa chiều a trước b, không phụ thuộc span nên
        đúng với mọi k khi giải incremental). Ràng buộc "anchor end <= (span+w)/2"
        cũ bị bỏ vì hai kiểu phá phản chiếu khác nhau không được dùng chung.
        Tịnh tiến và phản chiếu dùng chung được vì dịch trái không đổi thứ tự.
        """
        if not self.break_translation:
            return []

        vertices = self.graph.get_vertices()
        if not vertices:
            return []

        # [nhãn = w] = ¬G_{v,w+1} = le(v, w); nếu có đỉnh w = span thì luôn True, bỏ mệnh đề
        if all(v.weight < self.span for v in vertices):
            return [[self.le(v.id, v.weight) for v in vertices]]
        return []

    # ------------------------------------------------------------------ incremental
    def span_assumptions(self, k: int) -> list[int] | None:
        """span <= k  <=>  le(v, k) với mọi v."""
        if k >= self.span:
            return []                       # không cần ràng buộc thêm

        lits: list[int] = []
        for vertex in self.graph.get_vertices():
            if k < vertex.weight:
                return None                 # đỉnh này không thể kết thúc <= k
            lits.append(self.le(vertex.id, k))
        return lits

    def decode_ends(self, model: set[int]) -> dict[int, int]:
        """Nhãn = w + số biến G_{v,c} đúng (chuỗi đơn điệu đảm bảo tính liên tục)."""
        return {
            v.id: v.weight + sum(
                1 for c in range(v.weight + 1, self.span + 1) if self.ge(v.id, c) in model
            )
            for v in self.graph.get_vertices()
        }

    # ------------------------------------------------------------------ helpers
    def ge(self, vertex_id: int, label: int) -> int:
        """[nhãn >= label] = G_{v,label}, hợp lệ với w+1 <= label <= span."""
        w = self.weight[vertex_id]
        if not w + 1 <= label <= self.span:
            raise ValueError(
                f"G_(v={vertex_id},{label}) không phải biến (hợp lệ {w + 1}..{self.span})"
            )
        return self.get_var(("G", vertex_id, label))

    def le(self, vertex_id: int, label: int) -> int:
        """[nhãn <= label] = ¬G_{v,label+1}, hợp lệ với w <= label <= span-1."""
        return -self.ge(vertex_id, label + 1)