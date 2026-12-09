"""Benchmark nhiều solver trên nhiều instance cho bài toán BCM.

Mọi file kết quả được lưu trong thư mục <root>/result (cùng cấp với src/).
Mỗi cấu hình solver được chạy XONG HẲN trên mọi instance rồi mới sang cấu hình kế tiếp,
và mỗi cấu hình ghi ra MỘT FILE CSV riêng.

Cú pháp solver:  họ:chiến_lược[:khóa=giá_trị,khóa=giá_trị,...]
  - Dùng '+' để quét nhiều giá trị (tích Descartes), áp dụng cho cả chiến lược và tham số.
  - --set khóa=giá_trị đặt tham số chung cho mọi solver (spec ghi đè --set).

Thêm --unsave để chỉ xem kết quả ở terminal, không ghi/xóa file trong result/.

Ví dụ:
    python -m src.experiments.benchmark --data data/test.txt --solvers cp:cpsat --unsave
    python -m src.experiments.benchmark --data data/*.col --solvers cnf:plain cnf:incremental
    python -m src.experiments.benchmark --data data/ --solvers cnf:incremental:encoder=order cnf:incremental:encoder=sequential_counter --timeout 300 --repeat 3
    python -m src.experiments.benchmark --data data/ --solvers "cnf:incremental:encoder=ladder+order_2,break_reflection=0+1"
    python -m src.experiments.benchmark --data data/ --solvers "cnf:plain+incremental:encoder=order_2,incremental_mode=order+x"
    python -m src.experiments.benchmark --data data/ --set break_translation=0 --solvers cnf:incremental:encoder=ladder
"""

import argparse
import copy
import csv
import glob
import hashlib
import itertools
import json
import multiprocessing as mp
import os
import platform
import queue
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime

# benchmark.py nằm ở <root>/src/experiments/ nên gốc dự án là 2 cấp trên.
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Thư mục chứa toàn bộ file kết quả, cùng cấp với src/.
RESULT_DIR = os.path.join(ROOT, "result")

import src.encoders.bcm_problem
from src.data_reader.graph_reader import GraphReader
from src.solvers import SolverFamilyFactory

try:
    import src.solvers.cnf
    import src.solvers.cp  # noqa: F401  (đăng ký họ solver "mip")
except ModuleNotFoundError:  # họ cnf có thể đã được đăng ký sẵn
    pass

try:
    import src.solvers.mip  # noqa: F401
except ModuleNotFoundError:
    pass


try:
    import resource  # chỉ có trên Unix
except ImportError:  # pragma: no cover
    resource = None

TIMING_KEYS = ("t_encode", "t_load", "t_solve", "n_sat_calls")

# "timeout" ghi giới hạn thời gian của lần chạy (cần để tính PAR2 khi phân tích sau).
CSV_FIELDS = [
    "instance",
    "V",
    "E",
    "LB",
    "UB",
    "solver",
    "encoder_config",
    "span",
    "vars",
    "clauses",
    "cpu",
    "wall",
    *TIMING_KEYS,
    "peak_mem_mb",
    "timeout",
    "status",
    "error",
]


def peak_mem_mb():
    """Bộ nhớ đỉnh (MB) của process hiện tại. Gọi trong process con của solver.
    Lưu ý: process con được fork từ process cha nên con số có kèm phần bộ nhớ nền
    (Python + đồ thị đã nạp); chỉ nên so sánh tương đối giữa các cấu hình."""
    if resource is None:
        return None
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024 * 1024 if sys.platform == "darwin" else 1024)


def encoder_config(solver):
    """Cấu hình encoder THỰC TẾ (gồm cả giá trị mặc định không truyền), đọc từ encoder đã tạo."""
    enc = getattr(solver, "encoder", None)
    if enc is None:
        return None
    parts = []
    name = getattr(solver, "encoder_name", None)
    if name:
        parts.append(f"encoder={name}")
    for key in ("break_translation", "break_reflection", "incremental_mode"):
        if hasattr(enc, key):
            parts.append(f"{key}={getattr(enc, key)}")
    return ",".join(parts) or None


def git_commit():
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def cpu_model():
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def pysat_version():
    try:
        import pysat

        return getattr(pysat, "__version__", None)
    except ImportError:
        return None


def write_metadata(spec, csv_path, args, solver_args, files):
    """Ghi file .json cạnh CSV để sau này tra lại điều kiện chạy."""
    skip = {"solvers", "data", "set", "csv", "list", "clean", "unsave"}
    meta = {
        "spec": spec,
        "csv": os.path.basename(csv_path),
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "argv": sys.argv,
        "set": args.set,
        "timeout": args.timeout,
        "repeat": args.repeat,
        "instances": [os.path.basename(p) for p in files],
        "solver_args": {k: v for k, v in vars(solver_args).items() if k not in skip},
        "python": sys.version.split()[0],
        "pysat": pysat_version(),
        "platform": platform.platform(),
        "cpu": cpu_model(),
        "cpu_count": os.cpu_count(),
        "git_commit": git_commit(),
    }
    with open(os.path.splitext(csv_path)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2, default=str)


def solver_timing(solver):
    """Thời gian chi tiết do solver cộng dồn (CnfBCMSolver.timing); None nếu solver không có."""
    t = getattr(solver, "timing", None) or {}
    return {k: t.get(k) for k in TIMING_KEYS}


def mean_or_none(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


# ------------------------------------------------------------------ hàm dùng chung
def timed(func, *args, **kwargs):
    """Chạy func, trả về (kết quả, CPU time, wall time) tính bằng giây."""
    cpu0, wall0 = time.process_time(), time.perf_counter()
    result = func(*args, **kwargs)
    return result, time.process_time() - cpu0, time.perf_counter() - wall0


def lower_bound(graph) -> int:
    lb = max(v.weight for v in graph.get_vertices())
    for e in graph.get_edges():
        lb = max(lb, e.u.weight + e.v.weight + e.weight)
    return lb


def greedy_ub(graph) -> int:
    """UB hợp lệ: đặt từng đỉnh vào vị trí đầu tiên không xung đột."""
    adj = {v.id: [] for v in graph.get_vertices()}
    for e in graph.get_edges():
        adj[e.u.id].append((e.v, e.weight))
        adj[e.v.id].append((e.u, e.weight))

    ends = {}
    for v in sorted(graph.get_vertices(), key=lambda x: -len(adj[x.id])):
        start = 1
        while True:
            end = start + v.weight - 1
            if all(
                u.id not in ends
                or start - ends[u.id] > w  # v nằm sau u
                or ends[u.id] - u.weight + 1 - end > w  # v nằm trước u
                for u, w in adj[v.id]
            ):
                ends[v.id] = end
                break
            start += 1
    return max(ends.values())


def is_valid(graph, ends) -> bool:
    """Kiểm tra theo định nghĩa (1) của bài báo, độc lập với encoder."""
    for v in graph.get_vertices():
        if v.id not in ends or ends[v.id] < v.weight:
            return False
    for e in graph.get_edges():
        eu, ev = ends[e.u.id], ends[e.v.id]
        su, sv = eu - e.u.weight + 1, ev - e.v.weight + 1
        if not (sv - eu > e.weight or su - ev > e.weight):
            return False
    return True


# ------------------------------------------------------------------ thống kê CNF
_VAR_NAMES = (
    "number_of_variables",
    "num_variables",
    "num_vars",
    "n_vars",
    "nvars",
    "nof_vars",
    "n_variables",
)
_CLAUSE_NAMES = (
    "number_of_clauses",
    "num_clauses",
    "n_clauses",
    "nclauses",
    "nof_clauses",
    "n_cls",
)


def _read_attr(obj, names):
    """Lấy giá trị int từ method hoặc thuộc tính đầu tiên có trong obj."""
    for name in names:
        attr = getattr(obj, name, None)
        if attr is None:
            continue
        try:
            val = attr() if callable(attr) else attr
        except Exception:  # noqa: BLE001, S112
            continue
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    return None


def _find_value(root, names, max_depth=2):
    """Duyệt theo chiều rộng các thuộc tính lồng nhau, trả về giá trị đầu tiên tìm thấy."""
    seen, level = set(), [root]
    for depth in range(max_depth + 1):
        nxt = []
        for obj in level:
            if id(obj) in seen:
                continue
            seen.add(id(obj))
            val = _read_attr(obj, names)
            if val is not None:
                return val
            if depth < max_depth and hasattr(obj, "__dict__"):
                for v in vars(obj).values():
                    if v is None or isinstance(
                        v, (int, float, str, bytes, list, dict, set, tuple)
                    ):
                        continue
                    nxt.append(v)
        level = nxt
    return None


def cnf_stats(solver, with_clauses=True):
    """Số biến / mệnh đề (None nếu không tìm thấy).
    Lấy biến TRƯỚC vì đếm mệnh đề có thể encode lại và cấp thêm biến.
    Khi with_clauses=False tuyệt đối không gọi hàm đếm mệnh đề (có thể rất nặng)."""
    n_vars = _find_value(solver, _VAR_NAMES)
    n_clauses = _find_value(solver, _CLAUSE_NAMES) if with_clauses else None
    return {"vars": n_vars, "clauses": n_clauses}


def debug_attrs(solver):
    """Liệt kê thuộc tính của solver để chẩn đoán khi không tìm được thống kê."""
    try:
        return {k: type(v).__name__ for k, v in vars(solver).items()}
    except TypeError:
        return type(solver).__name__


# ------------------------------------------------------------------ chạy 1 lần
def _worker(q, family, strategy, graph, ub, lb, args):
    try:
        holder = {}

        def build_and_run():
            # Đo TOÀN BỘ: tạo solver/encoder (constructor) + encode + giải.
            solver = SolverFamilyFactory.create(family, strategy, graph, ub, lb, args)
            holder["solver"] = solver
            # Giữ span tốt nhất để nếu bị kill do timeout, process cha vẫn có lời giải.
            # Chỉ lấy số biến ở đây vì đếm mệnh đề có thể gọi lại encode() khá nặng.
            solver.on_improve = lambda span, ends: q.put(
                {
                    "progress": True,
                    "span": span,
                    "ends": dict(ends),
                    **cnf_stats(solver, with_clauses=False),
                    **solver_timing(solver),
                    "peak_mem_mb": peak_mem_mb(),
                    "encoder_config": encoder_config(solver),
                }
            )
            return solver.run()

        result, cpu, wall = timed(build_and_run)
        solver = holder["solver"]

        # Tính thống kê sau khi đo thời gian nên không ảnh hưởng cpu/wall.
        stats = cnf_stats(solver)
        extra = {}
        if stats["vars"] is None:
            extra["note"] = (
                f"không tìm thấy thống kê CNF; solver attrs={debug_attrs(solver)}"
            )
        q.put(
            {
                "span": result.span,
                "ends": result.ends,
                "optimal": bool(result.proven_optimal),
                "cpu": cpu,
                "wall": wall,
                **stats,
                **solver_timing(solver),
                "peak_mem_mb": peak_mem_mb(),
                "encoder_config": encoder_config(solver),
                **extra,
            }
        )
    except Exception as exc:  # noqa: BLE001
        q.put({"error": f"{type(exc).__name__}: {exc}"})


def run_once(family, strategy, graph, ub, lb, args, timeout):
    """Chạy solver trong process riêng để có thể kill khi quá thời gian."""
    ctx = (
        mp.get_context("fork")
        if "fork" in mp.get_all_start_methods()
        else mp.get_context()
    )
    q = ctx.Queue()
    p = ctx.Process(target=_worker, args=(q, family, strategy, graph, ub, lb, args))
    start = time.perf_counter()
    p.start()

    out, best = None, None
    while out is None:
        try:
            msg = q.get(timeout=0.2)
        except queue.Empty:
            if not p.is_alive():
                try:
                    msg = q.get(timeout=0.5)
                except queue.Empty:
                    msg = {"error": "solver process died"}
            elif timeout and time.perf_counter() - start > timeout:
                p.terminate()
                msg = {"timeout": True}
            else:
                continue

        if msg.get("progress"):  # lời giải trung gian: chỉ ghi nhớ, chưa kết thúc
            best = msg
            continue
        out = msg

    out["best"] = best  # lời giải tốt nhất đã thấy (None nếu chưa có)
    p.join(timeout=2)
    if p.is_alive():
        p.kill()
    return out


# ------------------------------------------------------------------ tiện ích
def natural_key(path):
    """Khóa sắp xếp tự nhiên: 'g2.col' đứng trước 'g10.col'."""
    name = os.path.basename(path).lower()
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]


def sort_files(files, order):
    if order == "size":
        return sorted(files, key=lambda f: (os.path.getsize(f), natural_key(f)))
    if order == "name":
        return sorted(files)
    return sorted(files, key=natural_key)  # natural (mặc định)


def expand_paths(patterns, order="natural"):
    files = []
    for pat in patterns:
        # Thử theo thư mục hiện tại trước, không có thì thử theo thư mục gốc dự án.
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
            raise SystemExit(
                f"Không tìm thấy dữ liệu cho '{pat}' "
                f"(đã thử: {', '.join(os.path.abspath(c) for c in candidates)})"
            )
        files += found
    # Sắp xếp lại toàn bộ danh sách (shell có thể đã bung glob theo thứ tự chữ cái).
    return sort_files(list(dict.fromkeys(files)), order)


def spec_tag(spec):
    """'cnf:incremental:encoder=order,sat=glucose4' -> 'cnf-incremental_encoder-order_sat-glucose4'."""
    parts = spec.split(":", 2)
    tag = "-".join(parts[:2])
    if len(parts) == 3 and parts[2]:
        tag += "_" + parts[2].replace(",", "_").replace("=", "-")
    return re.sub(r"[^A-Za-z0-9._-]", "_", tag)


def csv_prefix(specs, max_len=100):
    """Phần tên thể hiện solver + encoder (không gồm thời gian)."""
    tags = [spec_tag(s) for s in specs]
    body = "__".join(tags)
    if len(body) > max_len:
        digest = hashlib.md5("|".join(specs).encode()).hexdigest()[:6]
        if len(tags) == 1:
            body = f"{tags[0][:max_len]}_{digest}"
        else:
            body = "__".join(tags[:2]) + f"__plus{len(tags) - 2}_{digest}"
            body = body[: max_len + 20]
    return f"bcm_{body}"


def auto_csv_name(spec, stamp):
    """Một cấu hình -> một file. Ví dụ: bcm_cnf-incremental_encoder-order_20261110-1530.csv"""
    return f"{csv_prefix([spec])}_{stamp}.csv"


def clean_old_results(spec, keep_path):
    """Xóa các file kết quả cũ của CÙNG cấu hình (cùng prefix + đuôi thời gian).
    Không đụng tới file của cấu hình khác, file đặt tên tay hay file vừa tạo."""
    pattern = re.compile(rf"^{re.escape(csv_prefix([spec]))}_\d{{8}}-\d{{4}}\.csv$")
    removed = []
    for fname in os.listdir(RESULT_DIR):
        full = os.path.join(RESULT_DIR, fname)
        if pattern.match(fname) and os.path.abspath(full) != os.path.abspath(keep_path):
            os.remove(full)
            sidecar = os.path.splitext(full)[0] + ".json"  # file metadata đi kèm
            if os.path.exists(sidecar):
                os.remove(sidecar)
            removed.append(fname)
    return removed


def resolve_csv_path(csv_arg, spec, n_specs, stamp):
    """Mỗi cấu hình một file, nằm trong <root>/result.
    - Không truyền --csv: tự đặt tên theo cấu hình + thời gian.
    - Có --csv và chỉ 1 cấu hình: dùng đúng tên đó.
    - Có --csv và nhiều cấu hình: chèn tên cấu hình vào trước đuôi, vd out.csv -> out_<tag>.csv.
    Đường dẫn tuyệt đối giữ nguyên."""
    if csv_arg is None:
        name = auto_csv_name(spec, stamp)
    elif n_specs == 1:
        name = csv_arg
    else:
        stem, ext = os.path.splitext(csv_arg)
        name = f"{stem}_{spec_tag(spec)[:120]}{ext or '.csv'}"
    return name if os.path.isabs(name) else os.path.join(RESULT_DIR, name)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Benchmark các solver BCM",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Quét tham số: dùng '+' giữa các giá trị, vd "
        '"cnf:incremental:encoder=ladder+order_2,break_reflection=0+1" '
        "(tích Descartes). Mỗi cấu hình chạy xong hẳn rồi mới sang cấu hình kế "
        "và ghi ra một file CSV riêng.",
    )
    parser.add_argument(
        "--data",
        nargs="+",
        default=["data/test.txt"],
        help="file, thư mục hoặc glob pattern",
    )
    parser.add_argument(
        "--solvers",
        nargs="+",
        default=["cnf:plain", "cnf:incremental"],
        help="dạng họ:chiến_lược[:khóa=giá_trị,...]; dùng '+' để quét "
        "nhiều giá trị (cả chiến lược lẫn tham số)",
    )
    parser.add_argument(
        "--set",
        nargs="+",
        default=[],
        metavar="KEY=VALUE",
        help="tham số đặt chung cho mọi solver (tham số trong spec "
        "ghi đè), vd: --set break_translation=0 break_reflection=1",
    )
    parser.add_argument("--ub", type=int, default=None)
    parser.add_argument("--lb", type=int, default=None)
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="giới hạn thời gian (giây) cho mỗi lần chạy, áp dụng thống nhất cho "
        "mọi solver bằng cách kill process (status TIMEOUT, giữ best-so-far)",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="số lần lặp mỗi (instance, solver); lấy trung bình",
    )
    parser.add_argument(
        "--order",
        choices=["natural", "name", "size"],
        default="natural",
        help="thứ tự đọc file: natural (g2 trước g10), "
        "name (theo bảng chữ cái), size (nhỏ đến lớn)",
    )
    parser.add_argument(
        "--csv",
        default=None,
        help="tên file CSV trong result/. Bỏ trống thì mỗi cấu hình tự đặt "
        "tên theo solver/encoder + thời gian chạy. Nếu có nhiều cấu hình, "
        "tên cấu hình được chèn vào trước đuôi file",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="sau khi một cấu hình chạy xong, xóa file kết quả cũ của chính "
        "cấu hình đó trong result/ (chỉ áp dụng khi tên file tự sinh)",
    )
    parser.add_argument(
        "--unsave",
        action="store_true",
        help="chỉ in kết quả ra terminal, không lưu CSV/JSON "
        "(--csv và --clean bị bỏ qua)",
    )
    parser.add_argument("--list", action="store_true", help="liệt kê họ và chiến lược")
    for family in SolverFamilyFactory.all():
        family.add_arguments(parser)
    return parser


# ------------------------------------------------------------------ cấu hình solver / encoder
_TRUE = ("true", "yes", "y", "on")
_FALSE = ("false", "no", "n", "off")
_WARNED = set()


def coerce(value, current):
    """Ép kiểu theo giá trị mặc định; nếu mặc định là None/không có thì tự đoán."""
    low = value.strip().lower()
    if isinstance(current, bool):
        return low in _TRUE or low == "1"
    if low in ("none", "null"):
        return None
    if isinstance(current, int):
        return int(value)
    if isinstance(current, float):
        return float(value)
    if isinstance(current, str):
        return value
    # current là None hoặc không xác định: đoán kiểu
    if low in _TRUE:
        return True
    if low in _FALSE:
        return False
    for cast in (int, float):
        try:
            return cast(value)
        except ValueError:
            pass
    return value


def apply_items(ns, items, origin):
    """Ghi các 'khóa=giá_trị' vào ns.
    Khóa không có trong CLI của họ solver vẫn được ghi (để solver/encoder đọc được
    qua args.<khóa>) nhưng cảnh báo một lần, tránh gõ nhầm tên mà không biết."""
    for item in items:
        key, sep, value = item.partition("=")
        key = key.strip().replace("-", "_")
        if not sep or not key:
            raise SystemExit(
                f"Tham số '{item}' trong '{origin}' sai dạng, cần khóa=giá_trị. "
                f"Xem tên tham số bằng: python -m src.experiments.benchmark --help"
            )
        if not hasattr(ns, key) and key not in _WARNED:
            _WARNED.add(key)
            print(
                f"[cảnh báo] '{key}' không có trong CLI của họ solver; chỉ có tác dụng "
                f"nếu solver/encoder đọc args.{key}"
            )
        setattr(ns, key, coerce(value.strip(), getattr(ns, key, None)))


def expand_spec(spec):
    """'cnf:plain+incremental:encoder=a+b,x=0+1' -> danh sách spec đơn (tích Descartes)."""
    parts = spec.split(":", 2)
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise SystemExit(
            f"Solver '{spec}' sai dạng, cần họ:chiến_lược[:khóa=giá_trị,...]"
        )
    axes = []
    if len(parts) == 3 and parts[2]:
        for item in parts[2].split(","):
            key, sep, value = item.partition("=")
            if not sep or not key.strip():
                raise SystemExit(
                    f"Tham số '{item}' trong '{spec}' sai dạng, cần khóa=giá_trị"
                )
            axes.append([f"{key.strip()}={v.strip()}" for v in value.split("+")])
    out = []
    for strategy in parts[1].split("+"):
        for combo in itertools.product(*axes):
            tail = ":" + ",".join(combo) if combo else ""
            out.append(f"{parts[0]}:{strategy.strip()}{tail}")
    return out


def expand_specs(specs):
    """Bung toàn bộ spec, bỏ trùng nhưng giữ thứ tự."""
    return list(dict.fromkeys(s for spec in specs for s in expand_spec(spec)))


def parse_spec(spec, base_args):
    """'cnf:incremental' hoặc 'cnf:incremental:encoder=order,break_reflection=0'
    -> (family, strategy, args riêng cho lần chạy này).

    Thứ tự ưu tiên: mặc định của họ solver < --set < tham số trong spec.
    Nhờ vậy có thể so sánh nhiều encoder / cấu hình encoder trong cùng một lần benchmark.
    """
    parts = spec.split(":", 2)
    if len(parts) < 2:
        raise SystemExit(
            f"Solver '{spec}' sai dạng, cần họ:chiến_lược[:khóa=giá_trị,...]"
        )
    family, strategy = parts[0], parts[1]
    solver_args = copy.copy(base_args)
    apply_items(solver_args, getattr(base_args, "set", None) or [], "--set")
    if len(parts) == 3 and parts[2]:
        apply_items(solver_args, parts[2].split(","), spec)
    return family, strategy, solver_args


def fmt(x, nd=3):
    return "-" if x is None else f"{x:.{nd}f}"


# ------------------------------------------------------------------ chạy 1 cấu hình
def load_instances(files, args):
    """Đọc đồ thị và tính LB/UB một lần, dùng lại cho mọi cấu hình."""
    instances = []
    for path in files:
        graph = GraphReader(path).read()
        lb = args.lb if args.lb is not None else lower_bound(graph)
        ub = args.ub if args.ub is not None else greedy_ub(graph)
        instances.append(
            {
                "name": os.path.basename(path),
                "graph": graph,
                "lb": lb,
                "ub": ub,
                "n": len(graph.get_vertices()),
                "m": len(graph.get_edges()),
            }
        )
    return instances


def run_config(spec, args, instances, csv_path):
    """Chạy một cấu hình trên toàn bộ instance, ghi CSV ngay sau mỗi instance
    (csv_path=None: không lưu)
    (nếu bị dừng giữa chừng vẫn giữ được kết quả đã chạy). Trả về các dòng kết quả."""
    family, strategy, solver_args = parse_spec(spec, args)
    rows = []

    with open(csv_path or os.devnull, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        f.flush()

        for inst in instances:
            graph, lb, ub = inst["graph"], inst["lb"], inst["ub"]
            cpus, walls, runs, last = [], [], [], None
            status, span = None, None

            for _ in range(args.repeat):
                last = run_once(
                    family, strategy, graph, ub, lb, solver_args, args.timeout
                )
                if last.get("timeout"):
                    status = "TIMEOUT"
                    best = last.get("best")
                    if best and is_valid(graph, best["ends"]):
                        span = best["span"]
                        last["note"] = "best-so-far (chưa chứng minh tối ưu)"
                    break
                if "error" in last:
                    status = "ERROR"
                    break
                cpus.append(last["cpu"])
                walls.append(last["wall"])
                runs.append(last)

            if status is None:
                span = last["span"]
                if span is None:
                    status = "INFEASIBLE"
                elif not is_valid(graph, last["ends"]):
                    status = "INVALID"
                else:
                    status = "optimal" if last["optimal"] else "valid"

            cpu = statistics.mean(cpus) if cpus else None
            wall = (
                statistics.mean(walls)
                if walls
                else (args.timeout if status == "TIMEOUT" else None)
            )
            note = (last.get("error") or last.get("note") or "") if last else ""

            # Thống kê CNF: ưu tiên kết quả cuối, nếu không có (timeout) thì lấy lần cải thiện cuối.
            src = (
                last
                if last and last.get("vars") is not None
                else (last or {}).get("best") or {}
            )
            n_vars, n_clauses = src.get("vars"), src.get("clauses")

            # Thời gian chi tiết: trung bình các lần lặp; nếu timeout thì lấy số liệu
            # tại lần cải thiện cuối (chỉ là phần đã chạy được trước khi bị kill).
            t_src = runs or ([last["best"]] if last and last.get("best") else [])
            timing = {k: mean_or_none([r.get(k) for r in t_src]) for k in TIMING_KEYS}
            m_src = (
                last
                if last and last.get("peak_mem_mb") is not None
                else (last or {}).get("best") or {}
            )

            rec = {
                "instance": inst["name"],
                "V": inst["n"],
                "E": inst["m"],
                "LB": lb,
                "UB": ub,
                "solver": spec,
                "span": span,
                "vars": n_vars,
                "clauses": n_clauses,
                "encoder_config": m_src.get("encoder_config"),
                "cpu": cpu,
                "wall": wall,
                **timing,
                "peak_mem_mb": m_src.get("peak_mem_mb"),
                "timeout": args.timeout,
                "status": status,
                "error": note,
            }
            rows.append(rec)
            writer.writerow(rec)
            f.flush()

            print(
                f"   {inst['name']:<24}|V|={inst['n']:<5}|E|={inst['m']:<6}LB={lb:<5}UB={ub:<5}"
                f"span={span!s:>5}  vars={n_vars if n_vars is not None else '-'!s:>9}  "
                f"clauses={n_clauses if n_clauses is not None else '-'!s:>10}  "
                f"cpu={fmt(cpu):>9}  wall={fmt(wall):>9}  "
                f"enc={fmt(timing['t_encode']):>8}  load={fmt(timing['t_load']):>8}  "
                f"solve={fmt(timing['t_solve']):>9}  calls={fmt(timing['n_sat_calls'], 1):>5}  "
                f"mem={fmt(m_src.get('peak_mem_mb'), 0):>5}MB  "
                f"{status} {note}"
            )
    return rows


# ------------------------------------------------------------------ chính
def main():
    args = build_parser().parse_args()

    if args.list:
        for name in SolverFamilyFactory.names():
            print(f"{name}: {SolverFamilyFactory.get(name).strategies()}")
        return

    # Bung '+' thành các cấu hình riêng và kiểm tra sớm để lỗi dừng trước khi chạy lâu.
    args.solvers = expand_specs(args.solvers)
    valid, skipped = [], []
    for spec in args.solvers:
        family, strategy, spec_args = parse_spec(spec, args)
        if getattr(spec_args, "time_limit", None) is not None:
            raise SystemExit(
                f"Solver '{spec}': benchmark không nhận time_limit, "
                f"hãy dùng --timeout để mọi solver chịu cùng một giới hạn."
            )
        # Kiểm tra tên họ / chiến lược / encoder ngay từ đầu, thay vì để mỗi instance báo ERROR.
        try:
            fam = SolverFamilyFactory.get(family)
        except ValueError as exc:
            raise SystemExit(f"Solver '{spec}': {exc}")
        if strategy.lower() not in [s.lower() for s in fam.strategies()]:
            raise SystemExit(
                f"Solver '{spec}': chiến lược '{strategy}' không có trong "
                f"họ '{family}'. Hiện có: {fam.strategies()}"
            )
        enc = getattr(spec_args, "encoder", None)
        if enc is not None:
            from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory

            if enc.lower() not in BCMEncoderFactory.names():
                raise SystemExit(
                    f"Solver '{spec}': encoder '{enc}' không tồn tại. "
                    f"Hiện có: {BCMEncoderFactory.names()}"
                )
        # Loại tổ hợp vô nghĩa khi quét lưới (vd ladder + incremental_mode=x, plain + incremental_mode).
        check = getattr(fam, "validate", None)
        if check is not None:
            try:
                check(strategy, spec_args)
            except (TypeError, ValueError) as exc:
                skipped.append((spec, str(exc)))
                continue
        valid.append(spec)

    if skipped:
        print(f"Bỏ qua {len(skipped)} tổ hợp không hợp lệ:")
        for spec, reason in skipped:
            print(f"   - {spec}: {reason}")
        print()
    if not valid:
        raise SystemExit("Không còn cấu hình hợp lệ nào để chạy.")
    args.solvers = valid
    label_w = max(34, max(len(s) for s in args.solvers) + 2)
    n_specs = len(args.solvers)

    if args.unsave:
        csv_paths = {spec: None for spec in args.solvers}
        print(
            "--unsave: không lưu file nào"
            + (" (bỏ qua --csv/--clean)" if args.csv or args.clean else "")
        )
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        csv_paths = {
            spec: resolve_csv_path(args.csv, spec, n_specs, stamp)
            for spec in args.solvers
        }
        if len(set(csv_paths.values())) < n_specs:
            raise SystemExit(
                "Hai cấu hình trùng tên file CSV, hãy đổi --csv hoặc bỏ trống để tự đặt tên."
            )
        for p in csv_paths.values():
            os.makedirs(os.path.dirname(p), exist_ok=True)

    files = expand_paths(args.data, args.order)
    print(
        f"{len(files)} instance x {n_specs} cấu hình x {args.repeat} lần lặp "
        f"(mỗi cấu hình chạy xong hẳn rồi mới sang cấu hình kế)"
    )
    if args.set:
        print(f"--set áp dụng chung: {' '.join(args.set)}")
    print()

    instances = load_instances(files, args)

    records = []  # toàn bộ dòng kết quả của mọi cấu hình, dùng cho phần tổng kết
    for i, spec in enumerate(args.solvers, 1):
        csv_path = csv_paths[spec]
        print(f"### [{i}/{n_specs}] {spec}")
        if not args.unsave:
            print(f"    -> {csv_path}")
            write_metadata(spec, csv_path, args, parse_spec(spec, args)[2], files)
        rows = run_config(spec, args, instances, csv_path)
        records.extend(rows)

        # Xóa kết quả cũ SAU khi file mới đã ghi xong, để nếu lần chạy lỗi thì không mất dữ liệu cũ.
        if args.clean and not args.unsave:
            if args.csv is None:
                removed = clean_old_results(spec, csv_path)
                print(f"    đã xóa {len(removed)} file kết quả cũ của cấu hình này")
                for fname in removed:
                    print(f"       - {fname}")
            else:
                print("    --clean bị bỏ qua vì bạn tự đặt tên --csv.")
        print()

    # Cảnh báo nếu các cấu hình chứng minh tối ưu với span khác nhau trên cùng instance.
    for inst in instances:
        spans = {
            r["solver"]: r["span"]
            for r in records
            if r["instance"] == inst["name"] and r["status"] == "optimal"
        }
        if len(set(spans.values())) > 1:
            print(f"!! CẢNH BÁO {inst['name']}: span tối ưu khác nhau: {spans}")

    # ---------------------------------------------------------- tổng kết
    width = label_w + 125
    print("=" * width)
    print(
        f"{'Solver':<{label_w}}{'Solved':>8}{'Optimal':>9}{'Timeout':>9}{'Error':>7}"
        f"{'Avg wall':>11}{'Avg enc':>10}{'Avg load':>10}{'Avg solve':>11}{'Avg calls':>11}"
        f"{'Avg vars':>11}{'Avg clauses':>13}{'Wins':>6}"
    )
    print("-" * width)

    # "thắng" = nhanh nhất trong số solver chứng minh tối ưu trên instance đó
    wins = {s: 0 for s in args.solvers}
    for inst in instances:
        opt = [
            r
            for r in records
            if r["instance"] == inst["name"] and r["status"] == "optimal"
        ]
        if opt:
            wins[min(opt, key=lambda r: r["wall"])["solver"]] += 1

    for spec in args.solvers:
        rs = [r for r in records if r["solver"] == spec]
        solved = [r for r in rs if r["status"] in ("optimal", "valid")]
        optimal = [r for r in rs if r["status"] == "optimal"]
        tout = sum(r["status"] == "TIMEOUT" for r in rs)
        err = sum(r["status"] in ("ERROR", "INVALID") for r in rs)
        avg = statistics.mean(r["wall"] for r in optimal) if optimal else None
        vs = [r["vars"] for r in rs if r["vars"] is not None]
        cs = [r["clauses"] for r in rs if r["clauses"] is not None]
        avg_v = statistics.mean(vs) if vs else None
        avg_c = statistics.mean(cs) if cs else None
        # Thời gian chi tiết cũng chỉ tính trên các instance đạt optimal (giống Avg wall).
        avg_enc, avg_load, avg_solve, avg_calls = (
            mean_or_none([r[k] for r in optimal]) for k in TIMING_KEYS
        )
        print(
            f"{spec:<{label_w}}{len(solved):>8}{len(optimal):>9}{tout:>9}{err:>7}"
            f"{fmt(avg):>11}{fmt(avg_enc):>10}{fmt(avg_load):>10}{fmt(avg_solve):>11}"
            f"{fmt(avg_calls, 1):>11}{fmt(avg_v, 0):>11}{fmt(avg_c, 0):>13}{wins[spec]:>6}"
        )
    print("=" * width)
    if args.unsave:
        return
    print(f"Đã lưu {n_specs} file kết quả trong {RESULT_DIR}")
    for spec in args.solvers:
        print(f"   {os.path.basename(csv_paths[spec])}")


if __name__ == "__main__":
    main()
