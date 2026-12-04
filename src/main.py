"""Tính mật độ (density), số thành phần liên thông và một số thống kê cơ bản cho các đồ thị trong dataset.

Ví dụ:
    python main.py --data data/
    python main.py --data data/*.col --csv density.csv
"""

import argparse
import csv
import glob
import os
import re
import sys

# Thêm thư mục gốc dự án (chứa src/) vào sys.path. File này nằm ở <root>/src/.
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from src.data_reader.graph_reader import GraphReader


def natural_key(path):
    name = os.path.basename(path).lower()
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]


def expand_paths(patterns):
    files = []
    for pat in patterns:
        candidates = [pat] if os.path.isabs(pat) else [pat, os.path.join(ROOT, pat)]
        found = []
        for cand in candidates:
            if os.path.isdir(cand):
                found = glob.glob(os.path.join(cand, "*.col")) + glob.glob(
                    os.path.join(cand, "*.txt")
                )
            else:
                found = glob.glob(cand)
            if found:
                break
        if not found:
            raise SystemExit(f"Không tìm thấy dữ liệu cho '{pat}'")
        files += found
    uniq = list(dict.fromkeys(files))
    return sorted(uniq, key=natural_key)


def density(n: int, m: int) -> float:
    """Mật độ đồ thị vô hướng đơn: m / C(n, 2) = 2m / (n(n-1))."""
    if n < 2:
        return 0.0
    return 2 * m / (n * (n - 1))


class ConnectedComponents:
    """Đếm thành phần liên thông bằng union-find.
    Đỉnh cô lập tính là một thành phần kích thước 1."""

    def __init__(self, vertex_ids, edge_pairs):
        self.parent = {v: v for v in vertex_ids}
        self.size = {v: 1 for v in self.parent}
        for u, v in edge_pairs:
            self._union(u, v)

    def _find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]  # path halving
            x = self.parent[x]
        return x

    def _union(self, a, b):
        ra, rb = self._find(a), self._find(b)
        if ra == rb:
            return
        if self.size[ra] < self.size[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.size[ra] += self.size[rb]

    def sizes(self) -> list[int]:
        """Kích thước các thành phần, giảm dần."""
        return sorted(
            (self.size[v] for v, p in self.parent.items() if v == p), reverse=True
        )


def unique_edges(edges):
    """Bỏ self-loop, gộp cạnh trùng / hai chiều (u,v) và (v,u), giữ trọng số lớn nhất.
    Trả về dict {(a, b): weight} với a < b."""
    best = {}
    for e in edges:
        if e.u.id == e.v.id:
            continue
        key = (min(e.u.id, e.v.id), max(e.u.id, e.v.id))
        best[key] = max(best.get(key, e.weight), e.weight)
    return best


def analyze(path):
    graph = GraphReader(path).read()
    vertices = list(graph.get_vertices())
    raw_edges = list(graph.get_edges())
    edge_map = unique_edges(raw_edges)
    n, m = len(vertices), len(edge_map)

    degree = {v.id: 0 for v in vertices}
    for a, b in edge_map:
        degree[a] += 1
        degree[b] += 1
    degs = list(degree.values()) or [0]

    sizes = ConnectedComponents(degree.keys(), edge_map.keys()).sizes()
    weights = list(edge_map.values())

    return {
        "instance": os.path.basename(path),
        "V": n,
        "E": m,
        "self_loops": sum(1 for e in raw_edges if e.u.id == e.v.id),
        "density": density(n, m),
        "avg_degree": sum(degs) / n if n else 0.0,
        "max_degree": max(degs),
        "min_degree": min(degs),
        "components": len(sizes),
        "largest_component": sizes[0] if sizes else 0,
        "singletons": sizes.count(1),
        "sum_vertex_weight": sum(v.weight for v in vertices),
        "max_vertex_weight": max((v.weight for v in vertices), default=0),
        "avg_edge_weight": (sum(weights) / m) if m else 0.0,
        "max_edge_weight": max(weights, default=0),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Tính density và số thành phần liên thông của các đồ thị trong dataset"
    )
    parser.add_argument(
        "--data", nargs="+", default=["data/"], help="file, thư mục hoặc glob pattern"
    )
    parser.add_argument(
        "--csv", default=None, help="lưu kết quả ra file CSV (tuỳ chọn)"
    )
    args = parser.parse_args()

    files = expand_paths(args.data)
    rows = []
    for path in files:
        try:
            rows.append(analyze(path))
        except Exception as exc:  # noqa: BLE001
            print(f"Bỏ qua {path}: {exc}", file=sys.stderr)

    if not rows:
        raise SystemExit("Không đọc được đồ thị nào.")

    line = "-" * 87
    print(
        f"{'Instance':<28}{'|V|':>7}{'|E|':>9}{'Density':>10}{'AvgDeg':>9}{'MaxDeg':>8}"
        f"{'Comp':>6}{'Largest':>9}{'Single':>8}"
    )
    print(line)
    for r in rows:
        print(
            f"{r['instance']:<28}{r['V']:>7}{r['E']:>9}{r['density']:>10.4f}"
            f"{r['avg_degree']:>9.2f}{r['max_degree']:>8}"
            f"{r['components']:>6}{r['largest_component']:>9}{r['singletons']:>8}"
        )
    print(line)

    dens = [r["density"] for r in rows]
    disconnected = sum(1 for r in rows if r["components"] > 1)
    print(
        f"Số đồ thị: {len(rows)} | density nhỏ nhất {min(dens):.4f} | "
        f"lớn nhất {max(dens):.4f} | trung bình {sum(dens) / len(dens):.4f}"
    )
    print(
        f"Đồ thị liên thông: {len(rows) - disconnected} | không liên thông: {disconnected}"
    )

    if args.csv:
        csv_dir = os.path.dirname(args.csv)
        if csv_dir:
            os.makedirs(csv_dir, exist_ok=True)
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        print(f"Đã lưu {args.csv}")


if __name__ == "__main__":
    main()
