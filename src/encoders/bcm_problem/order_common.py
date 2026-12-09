from dataclasses import dataclass


class _Const:
    """Hằng logic, phủ định được bằng '-' giống literal."""

    negation: "_Const"

    def __neg__(self) -> "_Const":
        return self.negation


TRUE, FALSE = _Const(), _Const()
TRUE.negation, FALSE.negation = FALSE, TRUE

Lit = int | _Const
Edge = tuple[int, int, int]  # (a, b, e)


def make_clause(*lits: Lit) -> list[int] | None:
    """Rút gọn hằng. None: mệnh đề luôn đúng; []: UNSAT."""
    if any(lit is TRUE for lit in lits):
        return None
    return [lit for lit in lits if lit is not FALSE]


@dataclass(frozen=True)
class OrderDomain:
    """Miền nhãn [weight, span] của một đỉnh."""

    weight: int
    span: int
    s: list[int]  # s[i]: end >= weight + 1 + i

    def labels(self) -> range:
        return range(self.weight, self.span + 1)

    def ge(self, label: int) -> Lit:
        if label <= self.weight:
            return TRUE
        if label > self.span:
            return FALSE
        return self.s[label - self.weight - 1]

    def le(self, label: int) -> Lit:
        return -self.ge(label + 1)


def unique_edges(graph) -> list[Edge]:
    """Bỏ self-loop, gộp cạnh trùng / ngược chiều, giữ trọng số lớn nhất."""
    best: dict[tuple[int, int], int] = {}
    for edge in graph.get_edges():
        if edge.u.id == edge.v.id:
            continue
        key = tuple(sorted((edge.u.id, edge.v.id)))
        best[key] = max(best.get(key, edge.weight), edge.weight)
    return [(a, b, e) for (a, b), e in best.items()]


def before_clauses(da: OrderDomain, db: OrderDomain, e: int) -> list[list[int]]:
    """end_b >= end_a + e + w_b, tức: end_a >= t-d -> end_b >= t."""
    d = e + db.weight
    candidates = (
        make_clause(-da.ge(t - d), db.ge(t))
        for t in range(db.weight + 1, db.span + 2)
    )
    return [c for c in candidates if c is not None]


def split_reflection_edge(
    edges: list[Edge], domains: dict, enabled: bool
) -> tuple[list[list[int]], list[Edge]]:
    """Mã hóa cạnh nặng nhất theo một chiều; trả về (mệnh đề, cạnh còn lại)."""
    if not enabled or not edges:
        return [], edges
    heaviest = max(
        edges,
        key=lambda x: x[2] + domains[x[0]].weight + domains[x[1]].weight,
    )
    a, b, e = heaviest
    rest = [x for x in edges if x != heaviest]
    return before_clauses(domains[a], domains[b], e), rest