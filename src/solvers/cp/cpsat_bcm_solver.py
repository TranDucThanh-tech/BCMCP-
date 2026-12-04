from ortools.sat.python import cp_model

from src.graph.graph import Graph
from src.solvers.bcm_solver import BCMSolver, SolveResult
from src.solvers.cp.cp_solver_factory import CpSolverFactory


@CpSolverFactory.register("cpsat")
class CpSatBCMSolver(BCMSolver):
    """Mô hình CP dạng disjunctive, không dùng big-M tường minh.

    end[v] in [b(v), ub]. Mỗi cạnh chọn thứ tự bằng biến bool d:
       d     : u dưới v  =>  end[v] - b(v) >= end[u] + w
       not d : v dưới u  =>  end[u] - b(u) >= end[v] + w

    Tăng cường: NoOverlap (khoảng hở riêng từng đỉnh) và cận dưới MST trên
    clique, phá đối xứng lật ngược trên cạnh nặng nhất, warm start (tuỳ chọn)
    qua `hint` = {vertex_id: end}.

    `lb` phải là cận dưới hợp lệ, nếu không proven_optimal không đáng tin.
    Sau run(): `status_name` và `best_bound` dùng để thống kê.
    """

    def __init__(
        self,
        graph: Graph,
        ub: int,
        lb: int = 1,
        *,
        time_limit: float | None = None,
        workers: int = 8,
        hint: dict[int, int] | None = None,
    ) -> None:
        super().__init__(graph, ub, lb)
        self.time_limit = time_limit
        self.workers = workers
        self.hint = hint
        self.status_name = None
        self.best_bound = None

    def _build_model(self):
        vertices = self.graph.get_vertices()
        b = {v.id: v.weight for v in vertices}
        if self.lb > self.ub or any(x > self.ub for x in b.values()):
            return None, None

        model = cp_model.CpModel()
        end = {i: model.NewIntVar(b[i], self.ub, f"e_{i}") for i in b}
        span = model.NewIntVar(self.lb, self.ub, "span")
        for i in b:
            model.Add(end[i] <= span)

        edges = [(e.u.id, e.v.id, e.weight) for e in self.graph.get_edges()]
        adj = self._build_adjacency(b, edges)
        order, anchor = self._add_edge_constraints(model, end, b, edges)
        self._add_clique_constraints(model, end, span, b, adj)
        if self.hint is not None:
            self._add_hint(model, end, span, b, order, anchor)

        model.Minimize(span)
        return model, end

    @staticmethod
    def _build_adjacency(b, edges):
        """Cạnh song song: giữ trọng số lớn nhất."""
        adj = {i: {} for i in b}
        for u, v, w in edges:
            adj[u][v] = adj[v][u] = max(w, adj[u].get(v, w))
        return adj

    @staticmethod
    def _add_edge_constraints(model, end, b, edges):
        order = []
        for k, (u, v, w) in enumerate(edges):
            d = model.NewBoolVar(f"d_{k}_{u}_{v}")
            model.Add(end[v] - b[v] >= end[u] + w).OnlyEnforceIf(d)
            model.Add(end[u] - b[u] >= end[v] + w).OnlyEnforceIf(d.Not())
            order.append((u, v, d))

        # Phá đối xứng trên cạnh nặng nhất: lật ngược lời giải không đổi span
        anchor = None
        if edges:
            k = max(
                range(len(edges)),
                key=lambda i: b[edges[i][0]] + b[edges[i][1]] + edges[i][2],
            )
            u, v, d = order[k]
            model.Add(d == 1)
            anchor = (u, v)
        return order, anchor

    @staticmethod
    def _find_cliques(b, adj):
        """Clique tham lam từ mỗi đỉnh theo hai thứ tự, bỏ trùng, cỡ >= 3."""
        cliques = {}
        for s in adj:
            keys = (
                lambda x: (-b[x], -len(adj[x])),
                lambda x, s=s: (-(b[x] + adj[s][x]), -len(adj[x])),
            )
            for key in keys:
                clique = [s]
                for x in sorted(adj[s], key=key):
                    if all(x in adj[y] for y in clique):
                        clique.append(x)
                if len(clique) >= 3:
                    cliques.setdefault(frozenset(clique), clique)
        return list(cliques.values())

    @staticmethod
    def _mst_weight(clique, adj):
        """Prim trên đồ thị con đầy đủ của clique."""
        root, *rest = clique
        dist = {x: adj[root][x] for x in rest}
        total = 0
        while dist:
            x = min(dist, key=dist.get)
            total += dist.pop(x)
            for y, value in dist.items():
                dist[y] = min(value, adj[x][y])
        return total

    def _add_clique_constraints(self, model, end, span, b, adj):
        for k, clique in enumerate(self._find_cliques(b, adj)):
            intervals = []
            for x in clique:
                # Khoảng hở nhỏ nhất sau x so với mọi đỉnh khác trong clique
                gap = min(adj[x][y] for y in clique if y != x)
                intervals.append(
                    model.NewIntervalVar(
                        end[x] - b[x], b[x] + gap, end[x] + gap, f"I_{k}_{x}"
                    )
                )
            model.AddNoOverlap(intervals)
            # Chuỗi thứ tự trong clique là một cây khung, nên >= MST
            model.Add(span >= sum(b[x] for x in clique) + self._mst_weight(clique, adj))

    def _add_hint(self, model, end, span, b, order, anchor):
        hint = {i: x for i, x in self.hint.items() if i in b}
        if not hint:
            return
        # Lật hint nếu nó ngược chiều đã cố định
        if anchor is not None:
            u, v = anchor
            if u in hint and v in hint and hint[u] > hint[v]:
                top = max(hint.values())
                hint = {i: top - x + b[i] for i, x in hint.items()}
        for i, x in hint.items():
            model.AddHint(end[i], x)
        for u, v, d in order:
            if u in hint and v in hint:
                model.AddHint(d, hint[u] < hint[v])
        if len(hint) == len(b):
            model.AddHint(span, max(hint.values()))

    def run(self) -> SolveResult:
        """Build and solve the CP-SAT model, returning the best solution."""
        self.best_bound = None
        model, end = self._build_model()
        if model is None:
            self.status_name = "INFEASIBLE"
            return SolveResult(None, None)

        solver = cp_model.CpSolver()
        solver.parameters.num_workers = self.workers
        if self.time_limit is not None:
            solver.parameters.max_time_in_seconds = self.time_limit

        status = solver.Solve(model)
        self.status_name = solver.StatusName(status)
        if status == cp_model.MODEL_INVALID:
            raise ValueError(f"Mô hình không hợp lệ: {model.Validate()}")
        if status != cp_model.INFEASIBLE:
            self.best_bound = solver.BestObjectiveBound()
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return SolveResult(None, None)

        ends = {vid: solver.Value(var) for vid, var in end.items()}
        return SolveResult(
            max(ends.values()), ends, proven_optimal=(status == cp_model.OPTIMAL)
        )
