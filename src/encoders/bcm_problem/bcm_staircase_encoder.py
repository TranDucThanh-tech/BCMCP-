from src.bcm.bcm_problem import BCMProblem
from src.encoders.bcm_problem.bcm_encoder import BCMEncoder
from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory


@BCMEncoderFactory.register("staircase")
class BCMStaircaseEncoder(BCMEncoder):
    """Staircase encoding (có biến phụ) cho BMCP, cùng ý tưởng với bài BCP.

    Biến chính: x[v,p] = [end_v = w_v + p - 1], p = 1..n_v, n_v = span - w_v + 1.
    (dịch nhãn về vị trí p để miền của mỗi đỉnh luôn bắt đầu từ 1)

    Với mỗi đỉnh, miền vị trí [1..n_v] được chia thành các khối rộng k_v:
        khối j = [bs, be],  bs = j*k_v + 1,  be = min(bs + k_v - 1, n_v)
    Trong mỗi khối có các biến phụ
        Suf(p) = OR x[p..be]   (hậu tố)      Pre(p) = OR x[bs..p]   (tiền tố)
    Biến của cả khối B_j = Suf(bs) = Pre(be).

    - Đỉnh : at-most-one trong khối nhờ chuỗi Suf, exactly-one giữa các khối
             trên các biến B_j.
    - Cạnh : conflict <=> tồn tại s sao cho
                 end_u ∈ [s, s+e+w_u-1]  và  end_v ∈ [s, s+e+w_v-1].
             Cửa sổ của u dài e+w_u <= k_u nên rơi vào tối đa 2 khối:
             một hậu tố của khối trước + một tiền tố của khối sau -> đã có
             sẵn biến phụ. Mỗi cặp mảnh (u, v) cho 1 mệnh đề 2 literal.
             Mảnh nằm giữa khối (không phải tiền tố/hậu tố) dùng biến hiệu
                 D = Suf(lo) ∧ ¬Suf(hi+1)   (đúng vì mỗi đỉnh chỉ có 1 nhãn).

    Biến thứ lớp (giống file ladder): S_{v,c} = [nhãn của v >= c], c = w(v)+1 .. span,
    lấy qua get_var(("S", v, c)) và truy cập bằng ge()/le(). Chúng được nối với x bằng
        S_{v,c} <-> x[v,c] ∨ S_{v,c+1}   (S_{v,span} chính là x[v,span]).
    Nhờ đó span <= k chỉ cần một assumption ¬S_{v,k+1} cho mỗi đỉnh, như bên ladder.

    width = "vary" : k_v = max_e (e + w_v) trên các cạnh kề v (đỉnh cô lập: 1 khối).
    width = "fixed": mọi đỉnh không cô lập dùng k = max toàn cục.
    Giả định w >= 1 và e >= 0.
    """

    def __init__(self, bcm_problem: BCMProblem, width: str = "fixed"):
        super().__init__(bcm_problem)
        if width not in ("vary", "fixed"):
            raise ValueError(f"width phải là 'vary' hoặc 'fixed', nhận được {width!r}")
        self.width = width
        self.graph = bcm_problem.get_graph()
        self.span = bcm_problem.get_span()  # horizon = UB
        self.weight: dict[int, int] = {
            v.id: v.weight for v in self.graph.get_vertices()
        }

        # n_v: số nhãn khả dĩ của v
        self.n: dict[int, int] = {}
        for vid, w in self.weight.items():
            if self.span < w:
                raise ValueError(f"horizon {self.span} < weight {w} of vertex {vid}")
            self.n[vid] = self.span - w + 1

        self.k: dict[int, int] = self._compute_block_width()
        self._diff_defined: set[tuple] = set()  # các biến hiệu D đã được định nghĩa

    # ------------------------------------------------------------------ setup
    def _unique_edges(self) -> list[tuple[int, int, int]]:
        """Gộp cạnh trùng / hai chiều, giữ trọng số lớn nhất, bỏ self-loop."""
        best: dict[tuple[int, int], int] = {}
        for edge in self.graph.get_edges():
            if edge.u.id == edge.v.id:
                continue
            key = (min(edge.u.id, edge.v.id), max(edge.u.id, edge.v.id))
            best[key] = max(best.get(key, edge.weight), edge.weight)
        return [(a, b, w) for (a, b), w in best.items()]

    def _compute_block_width(self) -> dict[int, int]:
        """k_v = max_e (e + w_v): cửa sổ dài nhất của v luôn <= k_v."""
        need = {vid: 0 for vid in self.weight}
        for a, b, e in self._unique_edges():
            need[a] = max(need[a], e + self.weight[a])
            need[b] = max(need[b], e + self.weight[b])
        k_global = max(need.values(), default=1)

        k: dict[int, int] = {}
        for vid, nd in need.items():
            if nd == 0:  # đỉnh cô lập: một khối duy nhất
                raw = self.n[vid]
            elif self.width == "fixed":
                raw = k_global
            else:
                raw = nd
            k[vid] = max(1, min(raw, self.n[vid]))
        return k

    # ------------------------------------------------------------------ variables
    def _xp(self, vertex_id: int, p: int) -> int:
        """x[v,p] = [end_v = w_v + p - 1], 1 <= p <= n_v."""
        if not 1 <= p <= self.n[vertex_id]:
            raise ValueError(
                f"x(v={vertex_id}, p={p}) ngoài miền 1..{self.n[vertex_id]}"
            )
        return self.get_var(("X", vertex_id, p))

    def _range_var(self, vertex_id: int, lo: int, hi: int) -> int:
        """Biến cho OR x[lo..hi]; lo == hi thì chính là x. Khối đầy đủ dùng chung
        một biến cho cả vai trò tiền tố lẫn hậu tố."""
        if lo == hi:
            return self._xp(vertex_id, lo)
        return self.get_var(("R", vertex_id, lo, hi))

    def _blocks(self, vertex_id: int) -> list[tuple[int, int]]:
        n, k = self.n[vertex_id], self.k[vertex_id]
        return [(bs, min(bs + k - 1, n)) for bs in range(1, n + 1, k)]

    @staticmethod
    def _or_def(r: int, a: int, b: int) -> list[list[int]]:
        """r <-> (a ∨ b)."""
        return [[-a, r], [-b, r], [-r, a, b]]

    # ------------------------------------------------------------------ order variables
    def ge(self, vertex_id: int, label: int) -> int:
        """[nhãn >= label] = S_{v,label}, hợp lệ với w+1 <= label <= span.
        Cùng khóa ("S", v, label) với file ladder; riêng label = span trùng với x[v,span]."""
        w = self.weight[vertex_id]
        if not w + 1 <= label <= self.span:
            raise ValueError(
                f"S_(v={vertex_id},{label}) không phải biến (hợp lệ {w + 1}..{self.span})"
            )
        p = label - w + 1
        if p == self.n[vertex_id]:
            return self._xp(vertex_id, p)
        return self.get_var(("S", vertex_id, label))

    def le(self, vertex_id: int, label: int) -> int:
        """[nhãn <= label] = ¬S_{v,label+1}, hợp lệ với w <= label <= span-1."""
        return -self.ge(vertex_id, label + 1)

    def encode_order_variables(self, vertex_id: int) -> list[list[int]]:
        """Nối S với x:  S_{v,c} <-> x[v,c] ∨ S_{v,c+1},  c = span-1 .. w+1."""
        w, n = self.weight[vertex_id], self.n[vertex_id]
        clauses: list[list[int]] = []
        for p in range(n - 1, 1, -1):
            label = w + p - 1
            clauses.extend(
                self._or_def(
                    self.ge(vertex_id, label),
                    self._xp(vertex_id, p),
                    self.ge(vertex_id, label + 1),
                )
            )
        return clauses

    # ------------------------------------------------------------------ vertices
    def encode_block(self, vertex_id: int, bs: int, be: int) -> list[list[int]]:
        """Biến phụ + AMO bên trong một khối [bs, be].

        Hậu tố: Suf(p) <-> x[p] ∨ Suf(p+1),  p = be-1 .. bs
                 và  ¬x[p] ∨ ¬Suf(p+1)         (at-most-one trong khối)
        Tiền tố: Pre(p) <-> Pre(p-1) ∨ x[p],  p = bs+1 .. be-1
                 (Pre(be) = Suf(bs) đã có, Pre(bs) = x[bs])
        Phân hoạch: với mỗi p = bs+1 .. be-1,  B <-> Pre(p) ∨ Suf(p+1)  và
                 ¬Pre(p) ∨ ¬Suf(p+1)  (giúp propagate hai chiều giữa Pre, Suf, B)
        """
        clauses: list[list[int]] = []
        for p in range(be - 1, bs - 1, -1):
            x_p = self._xp(vertex_id, p)
            suf_next = self._range_var(vertex_id, p + 1, be)
            suf = self._range_var(vertex_id, p, be)
            clauses.extend(self._or_def(suf, x_p, suf_next))
            clauses.append([-x_p, -suf_next])
        for p in range(bs + 1, be):
            pre = self._range_var(vertex_id, bs, p)
            pre_prev = self._range_var(vertex_id, bs, p - 1)
            clauses.extend(self._or_def(pre, pre_prev, self._xp(vertex_id, p)))

        # Phân hoạch tại mỗi điểm cắt p: B <-> L ∨ R, L và R loại trừ nhau,
        # với L = Pre(p), R = Suf(p+1), B = biến cả khối.
        # p = bs bị bỏ qua vì trùng đúng với định nghĩa Suf(bs) ở trên.
        if be - bs >= 2:
            block = self._range_var(vertex_id, bs, be)
            for p in range(bs + 1, be):
                left = self._range_var(vertex_id, bs, p)
                right = self._range_var(vertex_id, p + 1, be)
                clauses += [
                    [-left, -right],
                    [-left, block],
                    [-right, block],
                    [-block, left, right],
                ]
        return clauses

    def _exactly_one(self, vertex_id: int, lits: list[int]) -> list[list[int]]:
        """Exactly-one trên các biến khối (pairwise nếu ít, sequential counter nếu nhiều)."""
        clauses: list[list[int]] = [list(lits)]
        m = len(lits)
        if m <= 1:
            return clauses
        if m <= 4:
            for i in range(m):
                for j in range(i + 1, m):
                    clauses.append([-lits[i], -lits[j]])
            return clauses

        s = [self.get_var(("EO", vertex_id, i)) for i in range(m - 1)]
        clauses.append([-lits[0], s[0]])
        for i in range(1, m - 1):
            clauses.append([-lits[i], s[i]])
            clauses.append([-s[i - 1], s[i]])
            clauses.append([-lits[i], -s[i - 1]])
        clauses.append([-lits[m - 1], -s[m - 2]])
        return clauses

    def encode_vertex_constraint(self) -> list[list[int]]:
        """Mỗi đỉnh đúng một nhãn: staircase trong khối + exactly-one giữa các khối."""
        clauses: list[list[int]] = []
        for vertex in self.graph.get_vertices():
            vid = vertex.id
            block_vars: list[int] = []
            for bs, be in self._blocks(vid):
                clauses.extend(self.encode_block(vid, bs, be))
                block_vars.append(self._range_var(vid, bs, be))
            clauses.extend(self._exactly_one(vid, block_vars))
            clauses.extend(self.encode_order_variables(vid))
        return clauses

    # ------------------------------------------------------------------ window
    def _piece_lit(
        self, vertex_id: int, lo: int, hi: int, bs: int, be: int, out: list[list[int]]
    ) -> int:
        """Literal cho [nhãn ∈ vị trí lo..hi] với [lo..hi] nằm trong khối [bs..be]."""
        if lo == bs:  # tiền tố (gồm cả khối đầy đủ)
            return self._range_var(vertex_id, bs, hi)
        if hi == be:  # hậu tố
            return self._range_var(vertex_id, lo, be)

        # nằm giữa khối: D <-> Suf(lo) ∧ ¬Suf(hi+1)
        key = ("D", vertex_id, lo, hi)
        s = self.get_var(key)
        if key not in self._diff_defined:
            self._diff_defined.add(key)
            a = self._range_var(vertex_id, lo, be)
            b = self._range_var(vertex_id, hi + 1, be)
            out.append([-a, b, s])
            out.append([-s, a])
            out.append([-s, -b])
        return s

    def encode_window(
        self, vertex_id: int, start_label: int, end_label: int, out: list[list[int]]
    ) -> list[int] | None:
        """Tách cửa sổ nhãn [start, end] (cắt vào [w, span]) thành các mảnh,
        trả về danh sách literal; nhãn của v ∈ cửa sổ <=> OR các literal.
        None nếu cửa sổ rỗng. Các mệnh đề định nghĩa biến hiệu (nếu có) được đẩy vào `out`."""
        w = self.weight[vertex_id]
        lo = max(start_label, w) - w + 1
        hi = min(end_label, self.span) - w + 1
        if lo > hi:
            return None

        k, n = self.k[vertex_id], self.n[vertex_id]
        lits: list[int] = []
        cur = lo
        while cur <= hi:
            bs = (cur - 1) // k * k + 1
            be = min(bs + k - 1, n)
            top = min(hi, be)
            lits.append(self._piece_lit(vertex_id, cur, top, bs, be, out))
            cur = top + 1
        return lits

    # ------------------------------------------------------------------ edges
    def encode_distance_constraint(self) -> list[list[int]]:
        """Encode edge-distance restrictions using forbidden intervals."""
        clauses: list[list[int]] = []
        span = self.span
        edges = self._unique_edges()

        # Thu hẹp miền (dư thừa về logic nhưng giúp propagate):
        # nhãn l của r chỉ khả thi nếu l <= span - e - w_o  hoặc  l >= e + w_r + w_o
        forbidden: dict[int, set[int]] = {}
        for a, b, e in edges:
            for r, o in ((a, b), (b, a)):
                wr, wo = self.weight[r], self.weight[o]
                lo = max(span - e - wo + 1, wr)
                hi = min(e + wr + wo - 1, span)
                if lo <= hi:
                    forbidden.setdefault(r, set()).update(range(lo, hi + 1))
        for r, labels in forbidden.items():
            wr = self.weight[r]
            for label in sorted(labels):
                clauses.append([-self._xp(r, label - wr + 1)])

        # Cửa sổ chung điểm bắt đầu s, độ dài e + w mỗi đầu mút
        for u, v, e in edges:
            wu, wv = self.weight[u], self.weight[v]
            for s in range(min(wu, wv), span + 1):
                pieces_u = self.encode_window(u, s, s + e + wu - 1, clauses)
                pieces_v = self.encode_window(v, s, s + e + wv - 1, clauses)
                if pieces_u is None or pieces_v is None:
                    continue
                for lu in pieces_u:
                    for lv in pieces_v:
                        clauses.append([-lu, -lv])
        return clauses

    # ------------------------------------------------------------------ symmetry
    def encode_symmetry_breaking(self) -> list[list[int]]:
        """1) Tịnh tiến: ít nhất một đỉnh ở nhãn w(v).
        2) Phản chiếu: trên cạnh nặng nhất (a, b) cấm "b đứng trước a":
               x[b,lb] -> ¬(end_a >= lb + e + w_a)
           Kết hợp ràng buộc cạnh, điều này ép a đứng trước b."""
        vertices = self.graph.get_vertices()
        if not vertices:
            return []

        clauses: list[list[int]] = []
        clauses.append([self._xp(v.id, 1) for v in vertices])

        edges = self._unique_edges()
        if edges:
            a, b, e = max(
                edges, key=lambda x: x[2] + self.weight[x[0]] + self.weight[x[1]]
            )
            wa, wb = self.weight[a], self.weight[b]
            for lb in range(wb, self.span + 1):
                x_b = self._xp(b, lb - wb + 1)
                pieces = self.encode_window(a, lb + e + wa, self.span, clauses)
                if pieces is None:
                    continue
                for la in pieces:
                    clauses.append([-x_b, -la])
        return clauses

    # ------------------------------------------------------------------ incremental
    def span_assumptions(self, k: int) -> list[int] | None:
        """span <= k  <=>  mọi đỉnh có nhãn <= k  <=>  ¬S_{v,k+1} (một literal mỗi đỉnh)."""
        if k >= self.span:
            return []

        lits: list[int] = []
        for vertex in self.graph.get_vertices():
            if k < vertex.weight:
                return None
            lits.append(self.le(vertex.id, k))
        return lits

    def decode_ends(self, model: set[int]) -> dict[int, int]:
        """Nhãn = w + p - 1 với x[v,p] đúng (exactly-one đảm bảo duy nhất)."""
        ends: dict[int, int] = {}
        for v in self.graph.get_vertices():
            for p in range(1, self.n[v.id] + 1):
                if self._xp(v.id, p) in model:
                    ends[v.id] = v.weight + p - 1
                    break
            else:
                raise RuntimeError(
                    f"Đỉnh {v.id} không có nhãn nào được gán trong model"
                )
        return ends
