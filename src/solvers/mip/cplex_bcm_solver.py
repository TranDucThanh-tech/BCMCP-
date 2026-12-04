# from docplex.mp.model import Model

# from src.solvers.bcm_solver import BCMSolver, SolveResult
# from src.solvers.mip.mip_solver_factory import MipSolverFactory


# @MipSolverFactory.register("cplex")
# class CplexBCMSolver(BCMSolver):
#     """Mô hình MIP dạng disjunctive với big-M, giải bằng CPLEX.

#     end[v] in [b(v), ub]. Mỗi cạnh có biến nhị phân d, M = ub + w:
#        end[v] - b(v) >= end[u] + w - M * (1 - d)
#        end[u] - b(u) >= end[v] + w - M * d

#     Tăng cường: cận dưới MST trên clique, phá đối xứng trên cạnh nặng nhất,
#     warm start (tuỳ chọn) qua `hint` = {vertex_id: end}.
#     """

#     @staticmethod
#     def _build_adjacency(b, edges):
#         """Cạnh song song: giữ trọng số lớn nhất."""
#         adj = {i: {} for i in b}
#         for u, v, w in edges:
#             adj[u][v] = adj[v][u] = max(w, adj[u].get(v, w))
#         return adj

#     @staticmethod
#     def _find_cliques(b, adj):
#         """Clique tham lam từ mỗi đỉnh theo hai thứ tự, bỏ trùng, cỡ >= 3."""
#         cliques = {}
#         for s in adj:
#             keys = (
#                 lambda x: (-b[x], -len(adj[x])),
#                 lambda x: (-(b[x] + adj[s][x]), -len(adj[x])),
#             )
#             for key in keys:
#                 clique = [s]
#                 for x in sorted(adj[s], key=key):
#                     if all(x in adj[y] for y in clique):
#                         clique.append(x)
#                 if len(clique) >= 3:
#                     cliques.setdefault(frozenset(clique), clique)
#         return list(cliques.values())

#     @staticmethod
#     def _mst_weight(clique, adj):
#         """Prim trên đồ thị con đầy đủ của clique."""
#         root, *rest = clique
#         dist = {x: adj[root][x] for x in rest}
#         total = 0
#         while dist:
#             x = min(dist, key=dist.get)
#             total += dist.pop(x)
#             for y in dist:
#                 dist[y] = min(dist[y], adj[x][y])
#         return total

#     def __init__(self, graph, ub, lb=1, *, time_limit=None, workers=8, hint=None):
#         super().__init__(graph, ub, lb)
#         self.time_limit = time_limit
#         self.workers = workers
#         self.hint = hint
#         self.status_name = None
#         self.best_bound = None

#     def _build_model(self):
#         b = {v.id: v.weight for v in self.graph.get_vertices()}
#         if self.lb > self.ub or any(x > self.ub for x in b.values()):
#             return None, None

#         model = Model(name="bcm")
#         end = {i: model.integer_var(lb=b[i], ub=self.ub, name=f"e_{i}") for i in b}
#         span = model.integer_var(lb=self.lb, ub=self.ub, name="span")
#         for i in b:
#             model.add_constraint(end[i] <= span)

#         edges = [(e.u.id, e.v.id, e.weight) for e in self.graph.get_edges()]
#         order = []
#         for k, (u, v, w) in enumerate(edges):
#             d = model.binary_var(name=f"d_{k}_{u}_{v}")
#             big_m = self.ub + w
#             model.add_constraint(end[v] - b[v] >= end[u] + w - big_m * (1 - d))
#             model.add_constraint(end[u] - b[u] >= end[v] + w - big_m * d)
#             order.append((u, v, d))

#         # Phá đối xứng trên cạnh nặng nhất
#         anchor = None
#         if edges:
#             k = max(
#                 range(len(edges)),
#                 key=lambda i: b[edges[i][0]] + b[edges[i][1]] + edges[i][2],
#             )
#             u, v, d = order[k]
#             d.lb = 1
#             anchor = (u, v)

#         adj = self._build_adjacency(b, edges)
#         for clique in self._find_cliques(b, adj):
#             model.add_constraint(
#                 span >= sum(b[x] for x in clique) + self._mst_weight(clique, adj)
#             )

#         if self.hint is not None:
#             self._add_hint(model, end, span, b, order, anchor)

#         model.minimize(span)
#         return model, end

#     def _add_hint(self, model, end, span, b, order, anchor):
#         hint = {i: x for i, x in self.hint.items() if i in b}
#         if not hint:
#             return
#         if anchor is not None:
#             u, v = anchor
#             if u in hint and v in hint and hint[u] > hint[v]:
#                 top = max(hint.values())
#                 hint = {i: top - x + b[i] for i, x in hint.items()}

#         start = model.new_solution()
#         for i, x in hint.items():
#             start.add_var_value(end[i], x)
#         for u, v, d in order:
#             if u in hint and v in hint:
#                 start.add_var_value(d, int(hint[u] < hint[v]))
#         if len(hint) == len(b):
#             start.add_var_value(span, max(hint.values()))
#         model.add_mip_start(start)

#     def run(self) -> SolveResult:
#         self.best_bound = None
#         model, end = self._build_model()
#         if model is None:
#             self.status_name = "INFEASIBLE"
#             return SolveResult(None, None)

#         try:
#             model.parameters.threads = self.workers
#             model.parameters.mip.tolerances.mipgap = 0.0
#             if self.time_limit is not None:
#                 model.parameters.timelimit = self.time_limit

#             solution = model.solve()
#             details = model.solve_details
#             code = details.status_code

#             if solution is None:
#                 # 103: MIP vô nghiệm, 3: vô nghiệm (giải như LP)
#                 self.status_name = "INFEASIBLE" if code in (3, 103) else "UNKNOWN"
#                 return SolveResult(None, None)

#             # 1: tối ưu (LP), 101/102: tối ưu (MIP)
#             optimal = code in (1, 101, 102)
#             self.status_name = "OPTIMAL" if optimal else "FEASIBLE"
#             self.best_bound = details.best_bound

#             ends = {vid: round(solution.get_value(var)) for vid, var in end.items()}
#             return SolveResult(max(ends.values()), ends, proven_optimal=optimal)
#         finally:
#             model.end()
