"""
plot_bcm.py - Phân tích kết quả BCM (Bandwidth Multicoloring) cho nhiều cấu hình SAT / CP-SAT.
Xuất rất nhiều bảng (Excel / CSV / PNG) và đồ thị so sánh, đặc biệt là PHÂN TÍCH ẢNH HƯỞNG TỪNG YẾU TỐ:
    encoder (order | ladder)  x  mode (plain | incremental)  x  break_translation (0|1)  x  break_reflection (0|1)

Cách dùng (đặt file này trong experiments/ hoặc cạnh thư mục result/):
    python3 -m experiments.plot_bcm
    python3 -m experiments.plot_bcm --clean                      # xóa kết quả cũ trong plots/ rồi chạy lại
    python3 -m experiments.plot_bcm --list                       # liệt kê file/cấu hình tìm thấy và cái nào được chọn
    python3 -m experiments.plot_bcm --ref "ladder-inc+tran+ref" --baseline "order-pla"
    python3 -m experiments.plot_bcm --type sat                   # bỏ cpsat (sat | cp | all, mặc định all)
    python3 -m experiments.plot_bcm --mode incremental --bt 1    # lọc theo mode / break_translation / break_reflection
    python3 -m experiments.plot_bcm --im o                       # chỉ incremental dùng biến order (o | x)
    python3 -m experiments.plot_bcm --encoders ladder            # lọc encoder (khớp chuỗi con, cả tên đầy đủ lẫn viết tắt seq; "=order" khớp chính xác)
    python3 -m experiments.plot_bcm --tl 3600 --hard 1 --min-time 0.1
    python3 -m experiments.plot_bcm --dir result --out plots --tag ladder_only --include ladder

Cấu hình và time limit ưu tiên đọc từ file .json đi kèm (spec, timeout); không có .json thì nhận diện theo tên file:
    bcm_cnf-<plain|incremental>_encoder-<enc>[_incremental_mode-<m>]_break_translation-<0|1>_break_reflection-<0|1>_<YYYYMMDD-HHMM>.csv
    bcm_cp-cpsat_<YYYYMMDD-HHMM>.csv
Nhãn cấu hình: "<enc>-<pla|inc>[+o|+x][+tran][+ref]", ví dụ "ladder-inc+o+tran"
    (+o / +x = kiểu biến incremental: order -> o, x -> x; chỉ có ở incremental; tran/ref chỉ ghi khi đang bật); CP-SAT: "cpsat".
Nếu một cấu hình có nhiều file (nhiều timestamp) chỉ lấy file mới nhất (--all-versions để giữ tất cả).

Cột CSV được tìm theo nhiều tên (không phân biệt hoa thường), thiếu cột nào thì phần dùng cột đó tự bỏ qua:
    instance | V/vertices | E/edges | status | wall/wall_time/time | span/objective | vars | clauses | conflicts
    encoding_time | solving_time | lb | ub

Yêu cầu: pip install pandas numpy matplotlib openpyxl
"""

import argparse
import itertools
import json
import math
import re
import shutil
import sys
import warnings
from numbers import Integral, Real
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from matplotlib.figure import Figure

matplotlib.use("Agg")
import matplotlib.pyplot as plt

warnings.filterwarnings("ignore")
plt.rcParams.update({"font.size": 9, "axes.grid": True, "grid.alpha": 0.3})

FN_RE = re.compile(r"^bcm_(?P<body>.+?)_(?P<ts>\d{8}-\d{4}(?:\d{2})?)$")
CNF_RE = re.compile(
    r"^cnf-(?P<mode>plain|incremental)_encoder-(?P<enc>.+?)"
    r"(?:_incremental_mode-(?P<imode>.+?))?"
    r"(?:_break_translation-(?P<bt>\d+))?(?:_break_reflection-(?P<br>\d+))?$"
)
TRAN_TAG, REF_TAG = "tran", "ref"  # đổi thành "t", "r" nếu muốn nhãn ngắn hơn
ENC_TAG = {
    "sequential_counter": "seq"
}  # viết tắt tên encoder trong nhãn (tên không có trong bảng: giữ nguyên)
ENC_ORDER = [
    "order",
    "ladder",
    "order_2",
    "seq",
]  # thứ tự ưu tiên khi so sánh/hiển thị encoder
IMODE_TAG = {
    "order": "o",
    "x": "x",
}  # incremental_mode-<tên> -> ký hiệu trong nhãn (tên lạ: giữ nguyên)
FACT = ["enc", "mode", "im", "bt", "br"]  # các yếu tố để so sánh cặp
FACT_NAME = {
    "enc": "encoder",
    "mode": "mode (plain/incremental)",
    "im": "biến incremental (o/x)",
    "bt": "break_translation",
    "br": "break_reflection",
}
SOLVED_SET = ["optimal", "opt", "solved"]
ALIAS = {
    "instance": ["instance", "name", "graph", "file"],
    "V": ["v", "n_vertices", "vertices", "nodes"],
    "E": ["e", "n_edges", "edges"],
    "span": ["span", "bandwidth", "objective", "obj"],
    "vars": ["vars", "variables", "num_vars", "n_vars"],
    "clauses": ["clauses", "num_clauses", "n_clauses"],
    "conflicts": ["conflicts"],
    "encoding_time": ["encoding_time", "encode_time"],
    "solving_time": ["solving_time", "solve_time"],
    "lb": ["lb", "lower_bound"],
    "ub": ["ub", "upper_bound"],
}
WALL_CANDS = ["wall", "wall_time", "time_used", "time", "cpu", "runtime", "total_time"]


# ----------------------------------------------------------------------------
# Tiện ích
# ----------------------------------------------------------------------------
def sgm(x, shift=1.0):
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    if len(x) == 0:
        return np.nan
    return float(np.exp(np.mean(np.log(np.maximum(x, 0) + shift))) - shift)


def gmean(x):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x) & (x > 0)]
    return float(np.exp(np.mean(np.log(x)))) if len(x) else np.nan


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, (bool, np.bool_)):
        return str(v)
    if isinstance(v, Integral):
        return f"{int(v):,}"
    if isinstance(v, Real):
        if np.isnan(v):
            return ""
        if np.isinf(v):
            return "inf"
        a = abs(v)
        if a >= 1000:
            return f"{v:,.0f}"
        if a >= 100:
            return f"{v:.1f}"
        if a >= 1:
            return f"{v:.2f}"
        if a == 0:
            return "0"
        return f"{v:.4f}"
    s = str(v)
    return "" if s == "nan" else s


def sign_p(na, nb):
    """Kiểm định dấu hai phía (binomial p=0.5)."""
    n = na + nb
    if n == 0:
        return np.nan
    k = min(na, nb)
    return float(min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n))


def family_of(name):
    n = str(name)
    m = re.match(r"^GEOM\d+([ab]?)(?:\.col)?", n)
    if m:
        return "GEOM" + m.group(1)
    m = re.match(r"^([A-Za-z]+)", n)
    return m.group(1) if m else "other"


FAILED = []


class section:
    """Khối an toàn: lỗi thì in cảnh báo rồi bỏ qua, không làm dừng cả script."""

    def __init__(self, name):
        self.name = name

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is None:
            return False
        if issubclass(et, (KeyboardInterrupt, SystemExit)):
            return False
        t = tb
        while t is not None and t.tb_next is not None:
            t = t.tb_next
        print(
            f"[!] Bỏ qua phần '{self.name}': {et.__name__}: {ev}  [dòng {t.tb_lineno if t else '?'}]"
        )
        FAILED.append(self.name)
        plt.close("all")
        return True


# ----------------------------------------------------------------------------
# Nhận diện cấu hình + đọc dữ liệu
# ----------------------------------------------------------------------------
def _csv_list(txt):
    return [t.strip().lower() for t in str(txt).split(",") if t.strip()] if txt else []


def parse_label(body):
    """-> dict(label, impl, stype, enc, mode, imode, bt, br)"""
    m = CNF_RE.match(body) if body.startswith("cnf-") else None
    if m:
        bt, br = m["bt"] or "0", m["br"] or "0"
        ms = "inc" if m["mode"] == "incremental" else "pla"
        im = (
            IMODE_TAG.get(m["imode"], m["imode"])
            if (m["mode"] == "incremental" and m["imode"])
            else ""
        )
        if im:
            ms += "+" + im
        suffix = ("+" + TRAN_TAG if bt != "0" else "") + (
            "+" + REF_TAG if br != "0" else ""
        )
        enc = ENC_TAG.get(m["enc"], m["enc"])
        return {
            "label": f"{enc}-{ms}{suffix}",
            "impl": "cnf",
            "stype": "sat",
            "enc": enc,
            "enc_full": m["enc"],
            "mode": m["mode"],
            "imode": m["imode"] or "",
            "im": im,
            "bt": bt,
            "br": br,
        }
    if body.startswith("cp-") or "cpsat" in body.lower():
        enc = body.removeprefix("cp-")
        return {
            "label": enc,
            "impl": "cp",
            "stype": "cp",
            "enc": enc,
            "enc_full": enc,
            "mode": "cp",
            "imode": "",
            "im": "",
            "bt": "-",
            "br": "-",
        }
    return {
        "label": body,
        "impl": "other",
        "stype": "other",
        "enc": body,
        "enc_full": body,
        "mode": "other",
        "imode": "",
        "im": "",
        "bt": "-",
        "br": "-",
    }


def _col(d, names):
    for n in names:
        if n in d.columns:
            s = pd.to_numeric(d[n], errors="coerce")
            if s.notna().any():
                return s
    return pd.Series(np.nan, index=d.index)


def read_meta(folder):
    """{tên file csv: (body đầy đủ | None, timeout | None)} đọc từ các file .json đi kèm.

    Tên file csv có thể bị cắt ngắn (..._break_reflecti_6132ca_...), còn trường 'spec' luôn đủ tham số.
    """
    res = {}
    for j in Path(folder).expanduser().glob("*.json"):
        try:
            meta = json.loads(j.read_text(encoding="utf-8"))
            name = Path(meta["csv"]).name
        except (OSError, ValueError, KeyError, TypeError):
            continue
        body = None
        parts = str(meta.get("spec", "")).split(":", 2)
        if len(parts) == 3 and parts[0] == "cnf":
            mode = parts[1]
            kv = dict(p.split("=", 1) for p in parts[2].split(",") if "=" in p)
            if "encoder" in kv:
                body = f"cnf-{mode}_encoder-{kv['encoder']}"
                if mode == "incremental" and kv.get("incremental_mode"):
                    body += f"_incremental_mode-{kv['incremental_mode']}"
                body += (
                    f"_break_translation-{kv.get('break_translation', 0)}"
                    f"_break_reflection-{kv.get('break_reflection', 0)}"
                )
        res[name] = (body, meta.get("timeout"))
    return res


def load_all(folder, a):
    files = sorted(Path(folder).expanduser().glob("bcm_*.csv"))
    if not files:
        sys.exit(
            f"Không tìm thấy file bcm_*.csv trong {Path(folder).resolve()}\n"
            f"  -> chỉ đúng thư mục bằng: --dir <đường dẫn tới thư mục result>"
        )
    types, modes, encs = (
        _csv_list(a.type) or ["all"],
        _csv_list(a.mode) or ["all"],
        _csv_list(a.encoders),
    )
    bts, brs, ims = _csv_list(a.bt), _csv_list(a.br), _csv_list(a.im)
    chosen, report = {}, []
    metas = read_meta(folder)
    for f in files:
        m = FN_RE.match(f.stem)
        body, ts = (m["body"], m["ts"]) if m else (f.stem[4:], "0")
        jbody, jtl = metas.get(f.name, (None, None))
        body = jbody or body  # ưu tiên 'spec' trong .json hơn tên file
        if (
            jbody is None
            and body.startswith("cnf-")
            and not CNF_RE.match(body).group("br")
        ):
            print(
                f"[!] {f.name}: không có .json và tên thiếu break_reflection -> nhãn có thể sai"
            )
        p = parse_label(body)
        label = f"{p['label']} @{ts}" if a.all_versions else p["label"]
        why = None
        if "all" not in types and p["stype"] not in types:
            why = f"type={p['stype']}"
        elif "all" not in modes and p["mode"] not in modes and p["impl"] == "cnf":
            why = f"mode={p['mode']}"
        elif ims and p["mode"] == "incremental" and p["im"].lower() not in ims:
            why = f"im={p['im']}"
        elif bts and p["impl"] == "cnf" and p["bt"] not in bts:
            why = f"bt={p['bt']}"
        elif brs and p["impl"] == "cnf" and p["br"] not in brs:
            why = f"br={p['br']}"
        elif encs and not any(
            (e[1:] in (p["enc"].lower(), p["enc_full"].lower()))
            if e.startswith("=")
            else (e in p["enc"].lower() or e in p["enc_full"].lower())
            for e in encs
        ):
            why = "encoder không khớp"
        elif a.include and not re.search(a.include, label):
            why = "không khớp --include"
        elif a.exclude and re.search(a.exclude, label):
            why = "khớp --exclude"
        report.append(
            {
                "file": f.name,
                "label": label,
                "type": p["stype"],
                "mode": p["mode"],
                "im": p["im"],
                "bt": p["bt"],
                "br": p["br"],
                "selected": "CÓ" if why is None else f"không ({why})",
            }
        )
        if why is None and (label not in chosen or ts > chosen[label]["ts"]):
            chosen[label] = dict(path=f, ts=ts, tl=jtl, **p)
    if a.list:
        with pd.option_context(
            "display.width", 250, "display.max_colwidth", 80, "display.max_rows", 500
        ):
            print(pd.DataFrame(report).to_string(index=False))
        sys.exit(0)
    n_skip = sum(1 for r in report if r["selected"] != "CÓ")
    if n_skip:
        print(
            f"  (bộ lọc/phiên bản cũ loại {n_skip}/{len(report)} file; dùng --list để xem chi tiết)"
        )
    TL = a.tl
    if TL is None:  # không truyền --tl: lấy 'timeout' trong .json
        tls = sorted({float(i["tl"]) for i in chosen.values() if i["tl"]})
        TL = tls[-1] if tls else 3600.0
        if len(tls) > 1:
            print(
                f"[!] Các file có timeout khác nhau {tls} -> dùng {TL}; so sánh có thể không công bằng"
            )
    frames = []
    for label, info in chosen.items():
        try:
            d = pd.read_csv(info["path"])
        except Exception as e:  # noqa: BLE001
            print(f"[!] Bỏ qua {info['path'].name}: {e}")
            continue
        d.columns = [str(c).strip().lower() for c in d.columns]
        icol = next((c for c in ALIAS["instance"] if c in d.columns), None)
        if icol is None:
            print(f"[!] Bỏ qua {info['path'].name}: thiếu cột instance")
            continue
        d = d[d[icol].notna()].copy()
        out = pd.DataFrame(
            {
                "instance": d[icol]
                .astype(str)
                .str.strip()
                .str.replace(r"\.col$", "", regex=True)
            }
        )
        for k in ("label", "impl", "enc", "mode", "im", "bt", "br", "stype"):
            out[k] = label if k == "label" else info[k]
        for c in [
            "V",
            "E",
            "span",
            "vars",
            "clauses",
            "conflicts",
            "encoding_time",
            "solving_time",
            "lb",
            "ub",
        ]:
            out[c] = _col(d, ALIAS[c]).values
        out["wall"] = np.nan
        for wc in WALL_CANDS:
            if wc in d.columns:
                tmp = pd.to_numeric(d[wc], errors="coerce")
                if tmp.notna().any():
                    out["wall"] = tmp.values
                    break
        if "status" in d.columns:
            st = (
                d["status"]
                .astype(str)
                .str.strip()
                .str.lower()
                .where(d["status"].notna(), "")
            )
        else:
            st = pd.Series("", index=d.index)
            print(f"[!] {info['path'].name}: thiếu cột status -> suy luận từ thời gian")
        out["status"] = st.values
        empty = out["status"].eq("")
        out.loc[empty & out["wall"].notna() & (out["wall"] < TL * 0.999), "status"] = (
            "optimal"
        )
        out.loc[empty & out["wall"].notna() & (out["wall"] >= TL * 0.999), "status"] = (
            "timeout"
        )
        out = out[out["status"] != ""]
        out = out[~(out["status"].isin(SOLVED_SET) & out["wall"].isna())]
        out = out.drop_duplicates("instance", keep="last")
        if out.empty:
            print(f"[!] Bỏ qua {info['path'].name}: không còn dòng hợp lệ")
            continue
        frames.append(out)
        print(f"  + {label:28s} {len(out):4d} dòng  <- {info['path'].name}")
    if not frames:
        sys.exit("Không có file nào hợp lệ.")
    df = pd.concat(frames, ignore_index=True)
    for c in ["V", "E"]:
        df[c] = df[c].fillna(df.groupby("instance")[c].transform("first"))
    df["V"] = df["V"].fillna(
        df["instance"].map(
            lambda n: float(m.group(1)) if (m := re.match(r"^GEOM(\d+)", n)) else np.nan
        )
    )
    df["solved"] = df["status"].isin(SOLVED_SET)
    df["wall_eff"] = np.where(df["solved"], df["wall"], TL).astype(float)
    df["wall_eff"] = df["wall_eff"].clip(upper=TL).fillna(TL)
    df["par2"] = np.where(df["solved"], df["wall_eff"], 2 * TL)
    df["family"] = df["instance"].map(family_of)
    df["sym"] = np.where(df["impl"] == "cnf", "T" + df["bt"] + "R" + df["br"], "-")
    return df, TL


# ----------------------------------------------------------------------------
# Lưu bảng
# ----------------------------------------------------------------------------
def table_png(df, path, title, better=None, row_hl=None, mask=None, max_rows=75):
    df = df.head(max_rows)
    keep_idx = not isinstance(df.index, pd.RangeIndex)
    off = 1 if keep_idx else 0
    cols = [str(c) for c in df.columns]
    headers = ([str(df.index.name or "")] if keep_idx else []) + cols
    vals = df.to_numpy(dtype=object)
    text = [
        ([str(df.index[r])] if keep_idx else []) + [fmt(v) for v in vals[r]]
        for r in range(len(df))
    ]
    nr, nc = len(text), len(headers)
    colors = [
        ["white" if r % 2 == 0 else "#f3f5f8" for _ in range(nc)] for r in range(nr)
    ]
    num = df.apply(pd.to_numeric, errors="coerce")
    num.columns = cols
    for col, how in (better or {}).items():
        if col in num.columns and num[col].notna().any():
            s = num[col]
            tgt = s.min() if how == "min" else s.max()
            for r in range(nr):
                if s.iloc[r] == tgt:
                    colors[r][cols.index(col) + off] = "#c6efce"
    if row_hl:
        hcols = [str(c) for c in row_hl[0] if str(c) in num.columns]
        for r in range(nr):
            row = num[hcols].iloc[r]
            if row.notna().any():
                tgt = row.min() if row_hl[1] == "min" else row.max()
                for c in hcols:
                    if row[c] == tgt:
                        colors[r][cols.index(c) + off] = "#c6efce"
    if mask is not None:
        m = (
            mask.reindex(index=df.index, columns=df.columns)
            .fillna(False)
            .to_numpy(dtype=bool)
        )
        for r in range(nr):
            for c in range(m.shape[1]):
                if m[r, c]:
                    colors[r][c + off] = "#f8cbad"
    heads = [
        h.replace("/", "\n", 1) if "/" in h and len(h) > 12 else h for h in headers
    ]
    widths = [
        max(
            max(len(x) for x in heads[i].split("\n")),
            max([len(t[i]) for t in text] + [1]),
            4,
        )
        for i in range(nc)
    ]
    fig, ax = plt.subplots(
        figsize=(min(max(6, sum(widths) * 0.085 + 0.6), 45), 0.27 * (nr + 2) + 1.3)
    )
    ax.axis("off")
    ax.set_title(title, fontsize=11, fontweight="bold", loc="left")
    tbl = ax.table(
        cellText=text,
        colLabels=heads,
        cellLoc="center",
        loc="upper center",
        cellColours=colors,
        colWidths=[w / sum(widths) for w in widths],
    )
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8)
    tbl.scale(1, 1.35)
    for c in range(nc):
        cell = tbl[0, c]
        cell.set_facecolor("#2f4b7c")
        cell.set_text_props(color="white", fontweight="bold")
        cell.set_height(cell.get_height() * 1.9)
    fig.savefig(path, dpi=130, bbox_inches="tight")
    plt.close(fig)


class Out:
    """Write generated analysis tables, charts, and workbooks to disk."""

    def __init__(self, root: str | Path) -> None:
        """Create output directories under the supplied root."""
        self.root = Path(root)
        self.tdir, self.cdir, self.gdir = (
            self.root / "tables_png",
            self.root / "csv",
            self.root / "charts",
        )
        for d in (self.tdir, self.cdir, self.gdir):
            d.mkdir(parents=True, exist_ok=True)
        self.tables, self.charts = {}, []

    def add(
        self,
        name: str,
        title: str,
        df: pd.DataFrame | None,
        better: dict[str, str] | None = None,
        hl: tuple[list[str], str] | None = None,
        mask: pd.DataFrame | None = None,
        png: bool = True,
    ) -> None:
        """Save a table as CSV and optionally render it as a PNG."""
        if df is None or len(df) == 0:
            df = pd.DataFrame({"kết quả": ["(không có dữ liệu)"]})
            better = hl = mask = None
        self.tables[name] = {"title": title, "df": df, "hl": hl}
        df.to_csv(self.cdir / f"{name}.csv", encoding="utf-8-sig")
        if png:
            try:
                table_png(df, self.tdir / f"{name}.png", title, better, hl, mask)
            except Exception as e:  # noqa: BLE001
                print(f"[!] Không vẽ được bảng PNG {name}: {e}")

    def fig(self, fig: Figure, name: str, title: str = "") -> None:
        """Save a chart and record its title for the output index."""
        fig.savefig(self.gdir / f"{name}.png", dpi=150, bbox_inches="tight")
        plt.close(fig)
        self.charts.append((name, title))

    def excel(self, path: str | Path) -> None:
        """Write all accumulated tables and an index sheet to an Excel file."""
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        used, rows = set(), []
        with pd.ExcelWriter(path, engine="openpyxl") as xw:
            for name, t in self.tables.items():
                sh = re.sub(r"[\[\]\*\?/\\:]", "_", name)[:31]
                while sh in used:
                    sh = sh[:28] + "_x"
                used.add(sh)
                rows.append((sh, t["title"]))
                df = t["df"]
                keep_idx = not isinstance(df.index, pd.RangeIndex)
                try:
                    df.to_excel(xw, sheet_name=sh, index=keep_idx)
                    ws = xw.sheets[sh]
                    for c in range(1, ws.max_column + 1):
                        cell = ws.cell(row=1, column=c)
                        cell.font = Font(bold=True, color="FFFFFF")
                        cell.fill = PatternFill("solid", fgColor="2F4B7C")
                        cell.alignment = Alignment(wrap_text=True, vertical="center")
                        w = max(
                            len(str(ws.cell(row=r, column=c).value or ""))
                            for r in range(1, min(ws.max_row, 60) + 1)
                        )
                        ws.column_dimensions[get_column_letter(c)].width = min(
                            max(10, w + 2), 48
                        )
                    ws.freeze_panes = ws.cell(row=2, column=2 if keep_idx else 1)
                except Exception as e:  # noqa: BLE001
                    print(f"[!] Sheet {sh}: {e}")
            pd.DataFrame(rows, columns=["sheet", "mô tả"]).to_excel(
                xw, sheet_name="INDEX", index=False
            )
            try:
                xw.book.move_sheet("INDEX", offset=-len(xw.book.sheetnames) + 1)
            except Exception as exc:  # noqa: BLE001
                print(f"[!] Không thể đặt sheet INDEX: {exc}")


# ----------------------------------------------------------------------------
# Bảng tổng hợp
# ----------------------------------------------------------------------------
SUM_BETTER = {
    "solved": "max",
    "timeouts": "min",
    "solved_pct": "max",
    "PAR2_mean": "min",
    "SGM_s": "min",
    "SGM_solved_s": "min",
    "mean_s": "min",
    "median_s": "min",
    "sum_solved_s": "min",
    "sum_total_s": "min",
    "sum_par2_s": "min",
}


def summary_table(d, configs):
    rows = {}
    for lab in configs:
        g = d[d["label"] == lab]
        if g.empty:
            continue
        s = g[g["solved"]]
        rows[lab] = {
            "n_inst": len(g),
            "solved": int(g["solved"].sum()),
            "timeouts": int((~g["solved"]).sum()),
            "solved_pct": 100 * g["solved"].mean(),
            "PAR2_mean": g["par2"].mean(),
            "SGM_s": sgm(g["wall_eff"]),
            "SGM_solved_s": sgm(s["wall"]),
            "mean_s": g["wall_eff"].mean(),
            "median_s": g["wall_eff"].median(),
            "max_solved_s": s["wall"].max() if len(s) else np.nan,
            "sum_solved_s": s["wall"].sum(),
            "sum_total_s": g["wall_eff"].sum(),
            "sum_par2_s": g["par2"].sum(),
            "avg_vars": g["vars"].mean(),
            "avg_clauses": g["clauses"].mean(),
        }
    if not rows:
        return pd.DataFrame()
    t = pd.DataFrame(rows).T
    for c in ["n_inst", "solved", "timeouts"]:
        t[c] = pd.to_numeric(t[c], errors="coerce").fillna(0).astype(int)
    t = t.sort_values(["solved", "PAR2_mean"], ascending=[False, True])
    t.index.name = "config"
    return t


def pairwise(P, tol=0.10):
    labs = list(P.columns)
    W = pd.DataFrame(0, index=labs, columns=labs, dtype=int)
    R = pd.DataFrame(np.nan, index=labs, columns=labs)
    for a in labs:
        for b in labs:
            if a == b:
                continue
            both = P[a].notna() & P[b].notna()
            if both.sum() == 0:
                continue
            W.loc[a, b] = int((P.loc[both, a] * (1 + tol) < P.loc[both, b]).sum())
            R.loc[a, b] = sgm(P.loc[both, b]) / max(1e-12, sgm(P.loc[both, a]))
    return W, R


def matrix_heatmap(M, title, out, name, ratio=False):
    n = len(M)
    fig, ax = plt.subplots(figsize=(max(6, 0.75 * n + 2), max(5, 0.65 * n + 1.5)))
    A = M.to_numpy(dtype=float)
    if ratio:
        im = ax.imshow(
            np.log2(np.where(A > 0, A, np.nan)), cmap="RdYlGn", vmin=-2, vmax=2
        )
    else:
        im = ax.imshow(A, cmap="Blues", vmin=0, vmax=max(1, np.nanmax(A)))
    ax.set_xticks(range(n))
    ax.set_yticks(range(n))
    ax.set_xticklabels(M.columns, rotation=60, ha="right", fontsize=7)
    ax.set_yticklabels(M.index, fontsize=7)
    ax.grid(False)
    for i in range(n):
        for j in range(n):
            if i != j and not np.isnan(A[i, j]):
                ax.text(
                    j,
                    i,
                    f"{A[i, j]:.2f}" if ratio else f"{int(A[i, j])}",
                    ha="center",
                    va="center",
                    fontsize=6,
                )
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("B (cột)")
    ax.set_ylabel("A (hàng)")
    fig.colorbar(im, ax=ax, shrink=0.7)
    out.fig(fig, name, title)


def find_root():
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "result").is_dir():
            return p
        if p.name == "src":
            return p.parent
    return Path.cwd()


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def main():
    ROOT = find_root()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "result"))
    ap.add_argument("--out", default=str(ROOT / "plots"))
    ap.add_argument(
        "--ref",
        default=None,
        help="cấu hình tham chiếu (chuỗi con nhãn); mặc định: cấu hình tốt nhất",
    )
    ap.add_argument(
        "--baseline",
        default=None,
        help="baseline tính speedup (chuỗi con nhãn); mặc định order-pla (không phá đối xứng)",
    )
    ap.add_argument(
        "--tl",
        type=float,
        default=None,
        help="time limit (s); mặc định: đọc từ .json, không có thì 3600",
    )
    ap.add_argument(
        "--min-time", type=float, default=0.1, help="ngưỡng 'không tầm thường' (s)"
    )
    ap.add_argument(
        "--hard",
        type=float,
        default=1.0,
        help="instance 'khó' nếu median thời gian >= ngưỡng (s)",
    )
    ap.add_argument("--all-versions", action="store_true")
    ap.add_argument("--type", default="all", help="sat | cp | all (ghép bằng dấu phẩy)")
    ap.add_argument("--mode", default="all", help="plain | incremental | all")
    ap.add_argument(
        "--im",
        default="",
        help="kiểu biến incremental: o,x (chỉ áp dụng cho cấu hình incremental)",
    )
    ap.add_argument("--bt", default="", help="break_translation: 0,1")
    ap.add_argument("--br", default="", help="break_reflection: 0,1")
    ap.add_argument("--encoders", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument(
        "--clean",
        action="store_true",
        help="xóa kết quả cũ (charts/, csv/, tables_png/, BCM_tables.xlsx, INDEX.md) trong thư mục lưu trước khi chạy; "
        "không đụng các thư mục --tag khác",
    )
    ap.add_argument("--include", default=None)
    ap.add_argument("--exclude", default=None)
    a = ap.parse_args()

    print("Đọc dữ liệu:")
    df, TL = load_all(a.dir, a)
    outdir = Path(a.out) / a.tag if a.tag else Path(a.out)
    if a.clean:
        n = 0
        for name in ("charts", "csv", "tables_png"):
            if (outdir / name).is_dir():
                shutil.rmtree(outdir / name)
                n += 1
        for name in ("BCM_tables.xlsx", "INDEX.md"):
            if (outdir / name).is_file():
                (outdir / name).unlink()
                n += 1
        print(f"--clean: đã xóa {n} mục kết quả cũ trong {outdir}")
    out = Out(outdir)

    def skey(l):
        r = df[df.label == l].iloc[0]
        return (r["impl"] != "cnf", r["enc"], r["mode"], r["im"], r["bt"], r["br"], l)

    configs = sorted(df["label"].unique(), key=skey)
    n_cfg = len(configs)
    fx = (
        df.drop_duplicates("label")
        .set_index("label")[["impl", "enc", "mode", "im", "bt", "br", "sym"]]
        .to_dict("index")
    )
    cmap = plt.get_cmap("tab10")
    enc_list = sorted(
        {fx[c]["enc"] for c in configs},
        key=lambda e: (ENC_ORDER.index(e) if e in ENC_ORDER else 99, e),
    )
    enc_col = {e: np.array(cmap(i % 10)[:3]) for i, e in enumerate(enc_list)}

    def _shade(c):  # màu theo encoder; plain = gốc, inc+o = nhạt hơn, inc+x = đậm hơn
        b, m, im = enc_col[fx[c]["enc"]], fx[c]["mode"], fx[c]["im"]
        if m == "incremental":
            b = b * 0.55 + 0.45 if im == "o" else b * 0.6
        return tuple(np.clip(b, 0, 1))

    color = {c: _shade(c) for c in configs}
    lstyle = {
        c: (
            "-"
            if fx[c]["mode"] == "plain"
            else ("--" if fx[c]["im"] == "o" else "-.")
            if fx[c]["mode"] == "incremental"
            else ":"
        )
        for c in configs
    }
    MK = {"T0R0": "o", "T0R1": "s", "T1R0": "^", "T1R1": "D"}
    mark = {c: MK.get(fx[c]["sym"], "*") for c in configs}

    meta = df.drop_duplicates("instance").set_index("instance")[["family", "V", "E"]]
    meta["dens"] = 2 * meta["E"] / (meta["V"] * (meta["V"] - 1))
    meta = meta.sort_values(["V", "family", "E"])
    inst_order = list(meta.index)
    fams_all = list(meta["family"].value_counts().index)

    P = df.pivot_table(
        index="instance", columns="label", values="wall_eff", aggfunc="first"
    ).reindex(index=inst_order, columns=configs)
    S = (
        df.assign(sv=df["solved"].astype(float))
        .pivot_table(index="instance", columns="label", values="sv", aggfunc="max")
        .reindex(index=inst_order, columns=configs)
        .fillna(0)
        > 0
    )
    common = list(P.index[P.notna().all(axis=1)])
    print(
        f"\n{n_cfg} cấu hình, {len(inst_order)} instance, {len(common)} instance chung, TL={TL}s"
    )
    best_t = P.where(S).min(axis=1)
    med_t = P.median(axis=1)
    hard_inst = list(P.index[med_t >= a.hard])
    summ_all = summary_table(df, configs)

    def resolve(txt, *cands):
        if txt:
            for c in configs:
                if txt.lower() in c.lower():
                    return c
            print(f"[!] Không tìm thấy cấu hình '{txt}'")
        for want in cands:
            for c in configs:
                if all(w in c for w in want):
                    return c
        return None

    ref = resolve(a.ref) or summ_all.index[0]
    base = resolve(a.baseline) if a.baseline else None
    if base is None:  # mặc định: order + plain, không phá đối xứng
        base = (
            next(
                (
                    c
                    for c in configs
                    if (fx[c]["enc"], fx[c]["mode"], fx[c]["bt"], fx[c]["br"])
                    == ("order", "plain", "0", "0")
                ),
                None,
            )
            or next((c for c in configs if fx[c]["mode"] == "plain"), None)
            or summ_all.index[-1]
        )
    if base == ref and n_cfg > 1:
        base = [c for c in summ_all.index if c != ref][-1]
    print(f"ref = {ref} | baseline = {base}")

    # cặp so sánh theo từng yếu tố
    cnf_cfg = [c for c in configs if fx[c]["impl"] == "cnf"]
    fpairs, FK, fvals = (
        {},
        {},
        {},
    )  # fpairs[pk] = (A, B, [(cfgA, cfgB)...]); FK[pk] = yếu tố; fvals[yếu tố] = các giá trị
    for f in FACT:
        vals = sorted(
            {fx[c][f] for c in cnf_cfg if f != "im" or fx[c]["mode"] == "incremental"},
            key=lambda v: (
                ENC_ORDER.index(v) if f == "enc" and v in ENC_ORDER else 99,
                v,
            ),
        )
        if f == "mode":
            vals = [v for v in ("plain", "incremental") if v in vals]
        if len(vals) < 2:
            continue
        fvals[f] = vals
        vpairs = list(
            itertools.combinations(vals, 2)
        )  # mọi cặp giá trị (encoder có thể có > 2 giá trị)
        for va, vb in vpairs:
            prs = [
                (c1, c2)
                for c1 in cnf_cfg
                if fx[c1][f] == va
                for c2 in cnf_cfg
                if fx[c2][f] == vb
                if all(
                    fx[c1][k] == fx[c2][k]
                    for k in FACT
                    if k != f and not (f == "mode" and k == "im")
                )
            ]
            if prs:
                pk = f if len(vpairs) == 1 else f"{f}:{va}>{vb}"
                fpairs[pk], FK[pk] = (va, vb, prs), f
    print(
        "Yếu tố có cặp so sánh:",
        {pk: f"{v[0]}→{v[1]} ({len(v[2])} cặp)" for pk, v in fpairs.items()},
    )
    TAB10 = [plt.get_cmap("tab10")(i) for i in range(10)]

    def pkn(pk):
        return re.sub(r"[^A-Za-z0-9_+]+", "_", pk)

    fcolor = dict(
        zip(FACT, ["tab:blue", "tab:orange", "tab:purple", "tab:green", "tab:red"])
    )

    def ctx(c, f, b=None):
        """Ngữ cảnh của cặp (các yếu tố còn lại). Với f='mode', kiểu biến lấy từ cấu hình incremental b."""
        parts = []
        for k in FACT:
            if k == f:
                continue
            src = b if (k == "im" and f == "mode" and b is not None) else c
            if k == "im" and fx[src]["mode"] != "incremental":
                continue
            parts.append(f"{k}={fx[src][k]}")
        return "/".join(parts)

    def pstat(la, lb_):
        both = P[la].notna() & P[lb_].notna()
        hb = [i for i in hard_inst if both.get(i, False)]
        nB = int((P.loc[both, lb_] * 1.1 < P.loc[both, la]).sum())
        nA = int((P.loc[both, la] * 1.1 < P.loc[both, lb_]).sum())

        def ratio(M):
            if M is None or la not in M or lb_ not in M:
                return np.nan
            r = (M.loc[both, lb_] / M.loc[both, la]).replace([np.inf, -np.inf], np.nan)
            return gmean(r)

        return {
            "solved_A": int(S.loc[both, la].sum()),
            "solved_B": int(S.loc[both, lb_].sum()),
            "PAR2_A": np.where(S.loc[both, la], P.loc[both, la], 2 * TL).mean()
            if both.any()
            else np.nan,
            "PAR2_B": np.where(S.loc[both, lb_], P.loc[both, lb_], 2 * TL).mean()
            if both.any()
            else np.nan,
            "SGM_A": sgm(P.loc[both, la]),
            "SGM_B": sgm(P.loc[both, lb_]),
            "speedup_SGM": sgm(P.loc[both, la]) / max(1e-12, sgm(P.loc[both, lb_])),
            "speedup_hard": (sgm(P.loc[hb, la]) / max(1e-12, sgm(P.loc[hb, lb_])))
            if hb
            else np.nan,
            "B_faster": nB,
            "A_faster": nA,
            "sign_p": sign_p(nA, nB),
            "vars_ratio_B_over_A": ratio(Vp),
            "clauses_ratio_B_over_A": ratio(Cp),
            "conflicts_ratio_B_over_A": ratio(Kp),
        }

    Vp = df.pivot_table(
        index="instance", columns="label", values="vars", aggfunc="first"
    ).reindex(index=inst_order, columns=configs)
    Cp = df.pivot_table(
        index="instance", columns="label", values="clauses", aggfunc="first"
    ).reindex(index=inst_order, columns=configs)
    Kp = df.pivot_table(
        index="instance", columns="label", values="conflicts", aggfunc="first"
    ).reindex(index=inst_order, columns=configs)
    nt_all = [i for i in inst_order if best_t.get(i, 0) >= a.min_time]
    ssum = pd.DataFrame()
    es = et = pd.DataFrame()

    # ======================= A. BẢNG TỔNG HỢP =======================
    with section("01-04 summary"):
        out.add(
            "01_summary_all",
            f"Tổng hợp tất cả instance (TL={TL}s, PAR2 = timeout tính {2 * TL}s)",
            summ_all,
            SUM_BETTER,
        )
        out.add(
            "02_summary_common",
            f"Tổng hợp trên {len(common)} instance chung",
            summary_table(df[df.instance.isin(common)], configs),
            SUM_BETTER,
        )
        out.add(
            "03_summary_hard",
            f"Instance khó (median >= {a.hard}s; {len(hard_inst)} instance)",
            summary_table(df[df.instance.isin(hard_inst)], configs),
            SUM_BETTER,
        )
        out.add(
            "04_summary_nontrivial",
            f"Instance nontrivial (best >= {a.min_time}s; {len(nt_all)} instance)",
            summary_table(df[df.instance.isin(nt_all)], configs),
            SUM_BETTER,
        )

    with section("05-06 theo họ"):
        fam_sgm = df.pivot_table(
            index="family", columns="label", values="wall_eff", aggfunc=sgm
        ).reindex(columns=configs)
        out.add(
            "05_by_family_SGM",
            "SGM thời gian (s) theo họ instance",
            fam_sgm,
            hl=(configs, "min"),
        )
        fs = (
            df.pivot_table(
                index="family", columns="label", values="solved", aggfunc="sum"
            )
            .reindex(columns=configs)
            .fillna(0)
            .astype(int)
        )
        fs.loc["(tổng)"] = fs.sum()
        out.add(
            "06_by_family_solved",
            "Số instance giải được theo họ",
            fs,
            hl=(configs, "max"),
        )
        ft = df.pivot_table(
            index="family", columns="label", values="wall_eff", aggfunc="sum"
        ).reindex(columns=configs)
        ft.loc["(tổng)"] = ft.sum()
        out.add(
            "06b_by_family_total_time",
            f"Tổng thời gian (s) theo họ (timeout = {TL}s)",
            ft,
            hl=(configs, "min"),
        )

    def bin_table(col, key, title, nb=6):
        s = meta[col].dropna()
        if s.nunique() < 2:
            return
        code = pd.qcut(s.rank(method="first"), q=min(nb, s.nunique()), labels=False)
        rng = s.groupby(code).agg(["min", "max", "count"])
        names = {
            k: f"{fmt(float(r['min']))}-{fmt(float(r['max']))} (n={int(r['count'])})"
            for k, r in rng.iterrows()
        }
        d = df[df.instance.isin(s.index)].copy()
        d["bin"] = d["instance"].map(code)
        t = d.pivot_table(
            index="bin", columns="label", values="wall_eff", aggfunc=sgm
        ).reindex(columns=configs)
        to = d.pivot_table(
            index="bin",
            columns="label",
            values="solved",
            aggfunc=lambda x: int((x.astype(float) == 0).sum()),
        ).reindex(columns=configs)
        t.index = [names[k] for k in t.index]
        to.index = [names[k] for k in to.index]
        t.index.name = to.index.name = col
        out.add(
            f"{key}_SGM", f"SGM thời gian (s) theo nhóm {title}", t, hl=(configs, "min")
        )
        out.add(
            f"{key}_timeouts", f"Số timeout theo nhóm {title}", to, hl=(configs, "min")
        )
        fig, axs = plt.subplots(1, 2, figsize=(15, 5.5))
        for ax, M, yl in zip(axs, [t, to], ["SGM thời gian (s)", "số timeout"]):
            for c in configs:
                ax.plot(
                    range(len(M)),
                    M[c].values,
                    ls=lstyle[c],
                    marker=mark[c],
                    ms=4,
                    color=color[c],
                    label=c,
                )
            ax.set_xticks(range(len(M)))
            ax.set_xticklabels(M.index, rotation=30, ha="right", fontsize=7)
            ax.set_ylabel(yl)
            ax.set_xlabel(title)
            if M is t:
                ax.set_yscale("log")
        axs[0].legend(fontsize=6, ncol=max(2, int(np.ceil(n_cfg / 14))))
        fig.suptitle(f"Độ khó theo {title}")
        out.fig(fig, f"{key}_lines", f"SGM & timeout theo {title}")

    with section("07 theo V / E / mật độ"):
        bin_table("V", "07a_by_V", "số đỉnh V")
        bin_table("E", "07b_by_E", "số cạnh E")
        bin_table("dens", "07c_by_density", "mật độ cạnh 2E/V(V-1)")

    with section("scalability"):
        fams = fams_all[:3]
        for xcol in ("V", "E"):
            fig, axs = plt.subplots(
                1, len(fams), figsize=(7 * len(fams), 5.5), squeeze=False
            )
            for ax, f in zip(axs[0], fams):
                for c in configs:
                    d = (
                        df[(df.label == c) & (df.family == f)]
                        .dropna(subset=[xcol])
                        .sort_values(xcol)
                    )
                    ax.plot(
                        d[xcol],
                        d["wall_eff"],
                        ls=lstyle[c],
                        marker=mark[c],
                        ms=3,
                        color=color[c],
                        label=c,
                    )
                    u = d[~d.solved]
                    ax.scatter(
                        u[xcol], u["wall_eff"], marker="x", color="red", s=30, zorder=5
                    )
                ax.set_yscale("log")
                ax.set_xlabel(xcol)
                ax.set_ylabel("Thời gian (s)")
                ax.set_title(f"Scalability theo {xcol} - {f} (x đỏ = timeout)")
            axs[0][0].legend(fontsize=6, ncol=max(2, int(np.ceil(n_cfg / 14))))
            out.fig(fig, f"scalability_by_{xcol}", f"Thời gian theo {xcol}, từng họ")

    # ======================= B. TỪNG INSTANCE / HẠNG / THẮNG =======================
    with section("08-09 theo instance"):
        P_out = meta.loc[inst_order, ["family", "V", "E"]].join(P)
        P_out["best_config"] = P.where(S).dropna(how="all").idxmin(axis=1)
        P_out["best_s"] = best_t
        mask_to = pd.DataFrame(False, index=P_out.index, columns=P_out.columns)
        mask_to[configs] = ~S
        out.add(
            "08_time_by_instance",
            "Thời gian (s) từng instance; cam = timeout, xanh = nhanh nhất",
            P_out,
            hl=(configs, "min"),
            mask=mask_to,
        )
        rank = P.where(S, np.inf).rank(axis=1, method="min")
        out.add(
            "09_rank_by_instance",
            "Hạng từng cấu hình trên mỗi instance (1 = tốt nhất, timeout xếp cuối)",
            meta.loc[inst_order, ["family", "V"]].join(rank),
            hl=(configs, "min"),
        )

    with section("10 thắng/hạng + phân bố hạng"):
        nontriv = best_t >= a.min_time
        win = P.le(best_t * 1.05, axis=0) & S
        strict = P.le(best_t, axis=0) & S
        uniq = {
            c: int((S[c] & ~S.drop(columns=[c]).any(axis=1)).sum()) if n_cfg > 1 else 0
            for c in configs
        }
        rank = P.where(S, np.inf).rank(axis=1, method="min")
        rk = rank.where(rank < np.inf)
        w = pd.DataFrame(
            {
                "wins_5%": win.sum(),
                "wins_5%_nontrivial": win[nontriv].sum(),
                "strict_best": strict.sum(),
                "strict_best_nontrivial": strict[nontriv].sum(),
                "avg_rank_all": rk.mean(),
                "avg_rank_nontrivial": rk[nontriv].mean(),
                "solved_unique": pd.Series(uniq),
            }
        ).reindex(configs)
        w = w.sort_values("wins_5%_nontrivial", ascending=False)
        w.index.name = "config"
        out.add(
            "10_wins_and_ranking",
            "Số instance nhanh nhất (±5%), hạng trung bình, solved_unique",
            w,
            {
                "wins_5%": "max",
                "wins_5%_nontrivial": "max",
                "strict_best": "max",
                "avg_rank_all": "min",
                "avg_rank_nontrivial": "min",
                "solved_unique": "max",
            },
        )
        bins = {
            "hạng 1": lambda r: r == 1,
            "hạng 2": lambda r: r == 2,
            "hạng 3": lambda r: r == 3,
            "hạng 4-6": lambda r: (r >= 4) & (r <= 6),
            "hạng >=7": lambda r: r >= 7,
        }
        rd = pd.DataFrame(
            {
                k: [int((fn(rank[c]) & S[c]).sum()) for c in configs]
                for k, fn in bins.items()
            },
            index=configs,
        )
        rd["unsolved"] = [int((~S[c] & P[c].notna()).sum()) for c in configs]
        rd.index.name = "config"
        out.add("10b_rank_distribution", "Phân bố hạng của từng cấu hình", rd)
        fig, ax = plt.subplots(figsize=(10, max(4, 0.4 * n_cfg + 1.5)))
        rd.plot.barh(stacked=True, ax=ax, colormap="RdYlGn_r", width=0.8)
        ax.invert_yaxis()
        ax.set_title("Phân bố hạng trên các instance")
        ax.legend(fontsize=7, ncol=3)
        out.fig(fig, "rank_distribution", "Phân bố hạng")
        s = w["avg_rank_nontrivial"].dropna().sort_values()
        fig, ax = plt.subplots(figsize=(8, max(4, 0.35 * len(s) + 1.5)))
        ax.barh(s.index, s.values, color=[color[c] for c in s.index])
        ax.invert_yaxis()
        for i, v in enumerate(s.values):
            ax.text(v, i, f" {v:.2f}", va="center", fontsize=7)
        ax.set_title("Hạng trung bình (nontrivial; thấp = tốt)")
        out.fig(fig, "bar_avg_rank", "Hạng trung bình")

    with section("11 đối sánh cặp"):
        Wm, Rm = pairwise(P)
        out.add("11_pairwise_wins", "Số instance hàng A nhanh hơn cột B > 10%", Wm)
        out.add(
            "12_pairwise_SGM_ratio",
            "SGM(B)/SGM(A) trên instance chung (>1: A nhanh hơn)",
            Rm,
        )
        matrix_heatmap(
            Wm, "Số instance A nhanh hơn B (>10%)", out, "pairwise_wins_matrix"
        )
        matrix_heatmap(
            Rm,
            "SGM(B)/SGM(A): xanh = hàng A nhanh hơn",
            out,
            "pairwise_ratio_matrix",
            ratio=True,
        )

    with section("13-14 speedup vs baseline"):
        sp = pd.DataFrame({c: P.loc[nt_all, base] / P.loc[nt_all, c] for c in configs})
        out.add(
            "13_speedup_vs_baseline",
            f"Speedup = time({base}) / time(config), instance nontrivial",
            sp,
            hl=(configs, "max"),
        )
        rows = []
        for c in configs:
            both = P[c].notna() & P[base].notna()
            bh = [i for i in hard_inst if both[i]]
            rows.append(
                {
                    "config": c,
                    "SGM_speedup_all": sgm(P.loc[both, base])
                    / max(1e-12, sgm(P.loc[both, c])),
                    "SGM_speedup_hard": (
                        sgm(P.loc[bh, base]) / max(1e-12, sgm(P.loc[bh, c]))
                    )
                    if bh
                    else np.nan,
                    "faster_than_base": int(
                        (P.loc[both, c] * 1.1 < P.loc[both, base]).sum()
                    ),
                    "slower_than_base": int(
                        (P.loc[both, c] > P.loc[both, base] * 1.1).sum()
                    ),
                }
            )
        ssum = (
            pd.DataFrame(rows)
            .set_index("config")
            .sort_values("SGM_speedup_hard", ascending=False)
        )
        out.add(
            "14_speedup_summary",
            f"Tóm tắt speedup so với baseline = {base}",
            ssum,
            {
                "SGM_speedup_all": "max",
                "SGM_speedup_hard": "max",
                "faster_than_base": "max",
            },
        )
        if nt_all and ref != base:
            r = np.log2(P.loc[nt_all, base] / P.loc[nt_all, ref])
            fig, ax = plt.subplots(figsize=(max(9, 0.3 * len(nt_all) + 3), 5))
            ax.bar(
                range(len(r)),
                r.values,
                color=np.where(r.values >= 0, "tab:green", "tab:red"),
            )
            ax.set_xticks(range(len(r)))
            ax.set_xticklabels(r.index, rotation=80, fontsize=6)
            ax.axhline(0, color="k", lw=0.8)
            ax.set_ylabel("log2(time baseline / time ref)")
            ax.set_title(f"Speedup của {ref} so với {base} (>0: ref nhanh hơn)")
            out.fig(
                fig, "speedup_ref_vs_baseline", "Speedup ref vs baseline từng instance"
            )
        s = ssum["SGM_speedup_hard"].dropna().sort_values()
        if len(s):
            fig, ax = plt.subplots(figsize=(9, max(4, 0.35 * len(s) + 1.5)))
            ax.barh(
                s.index,
                s.values,
                color=["tab:green" if v >= 1 else "tab:red" for v in s.values],
            )
            ax.axvline(1, color="k", lw=0.8)
            ax.set_xscale("log")
            ax.set_title(f"SGM speedup (instance khó) so với {base}")
            out.fig(fig, "speedup_summary_all_configs", "Speedup mọi cấu hình")

    # ======================= C. PHÂN TÍCH TỪNG YẾU TỐ =======================
    with section("30-31 bảng ảnh hưởng yếu tố"):
        rows, marg = [], []
        for pk, (va, vb, prs) in fpairs.items():
            f = FK[pk]
            sub = []
            for la, lb_ in prs:
                st = pstat(la, lb_)
                rows.append(
                    {
                        "factor": f"{FACT_NAME[f]}: {va}→{vb}",
                        "context": ctx(la, f, lb_),
                        "A": la,
                        "B": lb_,
                        **st,
                    }
                )
                sub.append(st)
            sp_ = [s["speedup_SGM"] for s in sub]
            sh = [s["speedup_hard"] for s in sub if not np.isnan(s["speedup_hard"])]
            nA, nB = sum(s["A_faster"] for s in sub), sum(s["B_faster"] for s in sub)
            marg.append(
                {
                    "factor": FACT_NAME[f],
                    "A→B": f"{va}→{vb}",
                    "n_pairs": len(sub),
                    "geo_speedup_SGM": gmean(sp_),
                    "geo_speedup_hard": gmean(sh) if sh else np.nan,
                    "mean_delta_solved(B-A)": np.mean(
                        [s["solved_B"] - s["solved_A"] for s in sub]
                    ),
                    "mean_delta_PAR2(B-A)": np.mean(
                        [s["PAR2_B"] - s["PAR2_A"] for s in sub]
                    ),
                    "B_faster_total": nB,
                    "A_faster_total": nA,
                    "sign_p_total": sign_p(nA, nB),
                    "pairs_B_better": int(sum(x > 1 for x in sp_)),
                }
            )
        fp = pd.DataFrame(rows)
        if len(fp):
            fp = fp.set_index("factor")
        out.add(
            "30_factor_pairs",
            "Từng cặp cấu hình chỉ khác 1 yếu tố (A→B; speedup>1: B nhanh hơn; ratio<1: B gọn hơn)",
            fp,
            {"speedup_SGM": "max", "speedup_hard": "max"},
        )
        mg = pd.DataFrame(marg)
        if len(mg):
            mg = mg.set_index("factor")
        out.add(
            "31_factor_marginal",
            "Hiệu ứng trung bình của từng yếu tố (geo-mean qua các cặp; sign_p<0.05: khác biệt có ý nghĩa)",
            mg,
            {
                "geo_speedup_SGM": "max",
                "geo_speedup_hard": "max",
                "mean_delta_PAR2(B-A)": "min",
            },
        )

    with section("32 lưới break_translation x break_reflection"):
        grid_metrics = {
            "solved": ("solved", "Số instance giải được", "Greens"),
            "PAR2_mean": ("PAR2_mean", "PAR2 trung bình (s)", "RdYlGn_r"),
            "SGM_s": ("SGM_s", "SGM thời gian (s)", "RdYlGn_r"),
        }
        groups = sorted({(fx[c]["enc"], fx[c]["mode"], fx[c]["im"]) for c in cnf_cfg})
        gname = {
            g: f"{g[0]}-{'pla' if g[1] == 'plain' else 'inc'}{'+' + g[2] if g[2] else ''}"
            for g in groups
        }
        (
            summary_table(df[df.instance.isin(hard_inst)], configs)
            if hard_inst
            else pd.DataFrame()
        )
        syms = ["T0R0", "T0R1", "T1R0", "T1R1"]
        for key, (col, ttl, _) in grid_metrics.items():
            g = pd.DataFrame(
                index=[gname[x] for x in groups], columns=syms, dtype=float
            )
            for gp in groups:
                for s_ in syms:
                    lab = [
                        c
                        for c in cnf_cfg
                        if (fx[c]["enc"], fx[c]["mode"], fx[c]["im"], fx[c]["sym"])
                        == (*gp, s_)
                    ]
                    if lab and lab[0] in summ_all.index:
                        g.loc[gname[gp], s_] = summ_all.loc[lab[0], col]
            g.index.name = "enc-mode(+im)"
            out.add(
                f"32_sym_grid_{key}",
                f"{ttl} theo (break_translation, break_reflection) cho từng encoder/mode",
                g,
                hl=(syms, "max" if key == "solved" else "min"),
            )
        fig, axs = plt.subplots(
            len(grid_metrics),
            len(groups),
            figsize=(3.3 * len(groups), 3.2 * len(grid_metrics)),
            squeeze=False,
        )
        for ri, (key, (col, ttl, cm)) in enumerate(grid_metrics.items()):
            for ci, gp in enumerate(groups):
                ax = axs[ri][ci]
                M = np.full((2, 2), np.nan)
                for bt in (0, 1):
                    for br in (0, 1):
                        lab = [
                            c
                            for c in cnf_cfg
                            if (fx[c]["enc"], fx[c]["mode"], fx[c]["im"], fx[c]["sym"])
                            == (*gp, f"T{bt}R{br}")
                        ]
                        if lab and lab[0] in summ_all.index:
                            M[bt, br] = summ_all.loc[lab[0], col]
                ax.imshow(M, cmap=cm)
                ax.grid(False)
                ax.set_xticks([0, 1])
                ax.set_yticks([0, 1])
                ax.set_xticklabels(["R0", "R1"])
                ax.set_yticklabels(["T0", "T1"])
                for i in range(2):
                    for j in range(2):
                        if not np.isnan(M[i, j]):
                            ax.text(
                                j,
                                i,
                                fmt(float(M[i, j])),
                                ha="center",
                                va="center",
                                fontsize=9,
                                fontweight="bold",
                            )
                ax.set_title(f"{gname[gp]}\n{ttl}", fontsize=8)
        fig.suptitle(
            "Hiệu ứng phá đối xứng: T = break_translation, R = break_reflection"
        )
        fig.tight_layout()
        out.fig(fig, "symmetry_grid", "Lưới T x R cho từng encoder/mode")

    with section("33 scatter từng yếu tố"):
        for pk, (va, vb, prs) in fpairs.items():
            f = FK[pk]
            nc = min(4, len(prs))
            nr = int(np.ceil(len(prs) / nc))
            fig, axs = plt.subplots(nr, nc, figsize=(4.6 * nc, 4.6 * nr), squeeze=False)
            lo = max(1e-4, np.nanmin(P.to_numpy(float)) * 0.8)
            famc = {fm: cmap(i % 10) for i, fm in enumerate(fams_all)}
            for k, (la, lb_) in enumerate(prs):
                ax = axs[k // nc][k % nc]
                both = P[la].notna() & P[lb_].notna()
                ax.scatter(
                    P.loc[both, la],
                    P.loc[both, lb_],
                    s=16,
                    c=[famc[meta.loc[i, "family"]] for i in P.index[both]],
                    alpha=0.85,
                )
                bad = both & (~S[la] | ~S[lb_])
                ax.scatter(
                    P.loc[bad, la], P.loc[bad, lb_], marker="x", color="red", s=34
                )
                ax.plot([lo, TL * 1.3], [lo, TL * 1.3], "k-", lw=0.8)
                ax.set_xscale("log")
                ax.set_yscale("log")
                ax.set_xlim(lo, TL * 1.3)
                ax.set_ylim(lo, TL * 1.3)
                ax.set_xlabel(f"A: {la}", fontsize=8)
                ax.set_ylabel(f"B: {lb_}", fontsize=8)
                ax.set_title(
                    f"{ctx(la, f, lb_)}\nB nhanh hơn {int((P.loc[both, lb_] * 1.1 < P.loc[both, la]).sum())} | chậm hơn {int((P.loc[both, la] * 1.1 < P.loc[both, lb_]).sum())}",
                    fontsize=8,
                )
            for k in range(len(prs), nr * nc):
                axs[k // nc][k % nc].axis("off")
            h = [
                plt.Line2D([], [], marker="o", ls="", color=famc[fm], label=fm)
                for fm in fams_all[:10]
            ]
            fig.legend(handles=h, loc="lower center", ncol=min(10, len(h)), fontsize=8)
            fig.suptitle(
                f"{FACT_NAME[f]}: {va} (A, trục x) vs {vb} (B, trục y). Dưới đường chéo = B nhanh hơn. x đỏ = có timeout",
                y=1.0,
            )
            fig.tight_layout(rect=(0, 0.04, 1, 1))
            out.fig(
                fig,
                f"factor_scatter_{pkn(pk)}",
                f"Scatter A vs B cho {FACT_NAME[f]}: {va} vs {vb}",
            )

    with section("34 phân bố log-ratio + bar hiệu ứng"):
        rows, data, labels, cols = [], [], [], []
        for pk, (va, vb, prs) in fpairs.items():
            f = FK[pk]
            for la, lb_ in prs:
                both = P[la].notna() & P[lb_].notna() & P.index.isin(nt_all)
                r = (
                    np.log2(P.loc[both, la] / P.loc[both, lb_])
                    .replace([np.inf, -np.inf], np.nan)
                    .dropna()
                )
                if len(r):
                    data.append(r.values)
                    labels.append(f"{pk}:{ctx(la, f, lb_)}")
                    cols.append(fcolor[f])
        if data:
            fig, ax = plt.subplots(figsize=(max(8, 0.6 * len(data) + 3), 6))
            bp = ax.boxplot(data, patch_artist=True, showfliers=True)
            for patch, c in zip(bp["boxes"], cols):
                patch.set_facecolor(c)
                patch.set_alpha(0.6)
            ax.axhline(0, color="k", lw=0.8)
            ax.set_xticks(range(1, len(data) + 1))
            ax.set_xticklabels(labels, rotation=70, ha="right", fontsize=6)
            ax.set_ylabel("log2(time A / time B)  (>0: B nhanh hơn)")
            ax.set_title(
                "Phân bố speedup từng cặp (instance nontrivial). Màu = yếu tố: "
                + ", ".join(sorted(set(FK.values())))
            )
            out.fig(fig, "factor_logratio_box", "Boxplot log-ratio từng cặp")
            nc_ = min(5, len(fpairs))
            nr_ = int(np.ceil(len(fpairs) / nc_))
            fig, axs = plt.subplots(
                nr_, nc_, figsize=(4.5 * nc_, 3.6 * nr_), squeeze=False
            )
            for ax in axs.ravel()[len(fpairs) :]:
                ax.axis("off")
            for ax, (pk, (va, vb, prs)) in zip(axs.ravel(), fpairs.items()):
                f = FK[pk]
                allr = []
                for la, lb_ in prs:
                    both = P[la].notna() & P[lb_].notna() & P.index.isin(nt_all)
                    allr += list(
                        np.log2(P.loc[both, la] / P.loc[both, lb_])
                        .replace([np.inf, -np.inf], np.nan)
                        .dropna()
                    )
                if allr:
                    ax.hist(
                        allr,
                        bins=30 if np.ptp(allr) > 1e-9 else 1,
                        color=fcolor[f],
                        alpha=0.8,
                    )
                ax.axvline(0, color="k", lw=0.8)
                ax.set_title(f"{FACT_NAME[f]}: {va}→{vb}", fontsize=9)
                ax.set_xlabel("log2(time A / time B)")
            fig.suptitle("Histogram speedup gộp mọi cặp (>0: B nhanh hơn)")
            out.fig(fig, "factor_logratio_hist", "Histogram log-ratio theo yếu tố")
        fp2 = out.tables.get("30_factor_pairs", {}).get("df")
        if fp2 is not None and "speedup_SGM" in fp2.columns:
            fig, axs = plt.subplots(1, 2, figsize=(15, max(4, 0.3 * len(fp2) + 1.5)))
            lab = [f"{i.split(':')[0]}|{c}" for i, c in zip(fp2.index, fp2["context"])]
            colb = [
                fcolor[
                    next((f for f in FACT if FACT_NAME[f] == i.split(":")[0]), "enc")
                ]
                for i in fp2.index
            ]
            for ax, col in zip(axs, ["speedup_SGM", "speedup_hard"]):
                v = fp2[col].astype(float).values
                ax.barh(range(len(v)), v, color=colb)
                ax.axvline(1, color="k", lw=0.8)
                ax.set_xscale("log")
                ax.set_yticks(range(len(v)))
                ax.set_yticklabels(lab, fontsize=6)
                ax.invert_yaxis()
                ax.set_title(col + " (>1: B nhanh hơn A)")
            out.fig(fig, "factor_effect_bar", "Speedup từng cặp yếu tố")

    with section("35 heatmap speedup từng instance x cặp"):
        cols_ = {}
        for pk, (va, vb, prs) in fpairs.items():
            f = FK[pk]
            for la, lb_ in prs:
                nm = f"{pk}:{ctx(la, f, lb_)}"
                cols_[nm] = np.log2(P[la] / P[lb_]).replace([np.inf, -np.inf], np.nan)
        if cols_:
            H = pd.DataFrame(cols_)
            top = list(med_t.sort_values(ascending=False).index[:60])
            H = H.loc[top]
            fig, ax = plt.subplots(
                figsize=(max(8, 0.5 * H.shape[1] + 4), max(6, 0.22 * len(H) + 2))
            )
            im = ax.imshow(
                H.to_numpy(float), aspect="auto", cmap="RdYlGn", vmin=-4, vmax=4
            )
            ax.set_xticks(range(H.shape[1]))
            ax.set_xticklabels(H.columns, rotation=75, ha="right", fontsize=6)
            ax.set_yticks(range(len(H)))
            ax.set_yticklabels(H.index, fontsize=6)
            ax.grid(False)
            fig.colorbar(
                im, ax=ax, label="log2(time A / time B); xanh = B nhanh hơn", shrink=0.7
            )
            ax.set_title("Speedup từng yếu tố trên 60 instance khó nhất")
            out.fig(fig, "factor_instance_heatmap", "Heatmap speedup yếu tố x instance")

    def cactus(cfgs, title, name, sub=None, ax=None, colors=None):
        own = ax is None
        if own:
            fig, ax = plt.subplots(figsize=(9, 6))
        for c in cfgs:
            d = df[(df.label == c) & df.solved]
            if sub is not None:
                d = d[d.instance.isin(sub)]
            t = np.sort(d["wall"].to_numpy())
            if len(t):
                ax.plot(
                    np.arange(1, len(t) + 1),
                    t,
                    ls=lstyle[c],
                    marker=mark[c],
                    ms=3,
                    lw=1.3,
                    color=(colors or color)[c],
                    label=c,
                )
        ax.set_yscale("log")
        ax.axhline(TL, color="red", lw=0.8, ls=":")
        ax.set_xlabel("Số instance giải tối ưu")
        ax.set_ylabel("Thời gian (s, log)")
        ax.set_title(title, fontsize=9)
        ax.legend(fontsize=6, ncol=max(2, int(np.ceil(n_cfg / 14))))
        if own:
            out.fig(fig, name, title)

    with section("36 cactus"):
        cactus(configs, "Cactus - tất cả cấu hình", "cactus_all")
        cactus(
            list(summ_all.index[: min(6, n_cfg)]),
            "Cactus - 6 cấu hình tốt nhất",
            "cactus_top6",
        )
        for key, vals in [
            ("enc", sorted({fx[c]["enc"] for c in cnf_cfg})),
            ("mode", ["plain", "incremental"]),
            ("im", sorted({fx[c]["im"] for c in cnf_cfg if fx[c]["im"]})),
        ]:
            for v in vals:
                cc = [c for c in cnf_cfg if fx[c][key] == v]
                if cc and len(cc) < len(cnf_cfg):
                    cactus(cc, f"Cactus - {FACT_NAME[key]} = {v}", f"cactus_{key}_{v}")
        for s_ in ["T0R0", "T0R1", "T1R0", "T1R1"]:
            cc = [c for c in cnf_cfg if fx[c]["sym"] == s_]
            if cc and len(cc) < len(cnf_cfg):
                cactus(cc, f"Cactus - nhóm {s_}", f"cactus_{s_}")
        if fvals:
            fig, axs = plt.subplots(
                1, len(fvals), figsize=(6.5 * len(fvals), 5.5), squeeze=False
            )
            for ax, (f, fv) in zip(axs[0], fvals.items()):
                vc = dict(zip(fv, TAB10))
                for c in cnf_cfg:
                    if fx[c][f] in vc:
                        d = np.sort(df[(df.label == c) & df.solved]["wall"].to_numpy())
                        ax.plot(
                            np.arange(1, len(d) + 1),
                            d,
                            color=vc[fx[c][f]],
                            lw=1.2,
                            alpha=0.8,
                        )
                for v_, c_ in vc.items():
                    ax.plot([], [], color=c_, label=f"{v_}")
                ax.set_yscale("log")
                ax.legend()
                ax.set_title(f"{FACT_NAME[f]}", fontsize=9)
                ax.set_xlabel("Số instance giải")
                ax.set_ylabel("Thời gian (s)")
            fig.suptitle(
                "Cactus tô màu theo giá trị của từng yếu tố (mỗi đường = 1 cấu hình)"
            )
            out.fig(fig, "cactus_by_factor_color", "Cactus tô màu theo yếu tố")

    with section("37 virtual best theo nhóm yếu tố"):
        fig, axs = plt.subplots(
            1, max(1, len(fvals)), figsize=(5.5 * max(1, len(fvals)), 5), squeeze=False
        )
        rows = []
        for ax, (f, fv) in zip(axs[0], fvals.items()):
            for v, c0 in zip(fv, TAB10):
                cc = [c for c in cnf_cfg if fx[c][f] == v]
                t = P[cc].where(S[cc]).min(axis=1).dropna().sort_values().to_numpy()
                ax.step(
                    t,
                    np.arange(1, len(t) + 1),
                    where="post",
                    color=c0,
                    label=f"VBS[{f}={v}]",
                )
                rows.append(
                    {
                        "factor": FACT_NAME[f],
                        "value": v,
                        "n_configs": len(cc),
                        "solved_by_VBS": len(t),
                        "sum_time_s": float(t.sum()),
                        "SGM_s": sgm(P[cc].where(S[cc]).min(axis=1).fillna(TL)),
                    }
                )
            ax.set_xscale("log")
            ax.legend()
            ax.set_title(f"{FACT_NAME[f]}", fontsize=9)
            ax.set_xlabel("Thời gian (s)")
            ax.set_ylabel("Số instance giải")
        fig.suptitle("Virtual-best của từng giá trị yếu tố (nhóm nào bao phủ tốt hơn)")
        out.fig(fig, "factor_vbs_ecdf", "VBS theo yếu tố")
        out.add(
            "37_factor_vbs",
            "Virtual-best solver của từng giá trị yếu tố",
            pd.DataFrame(rows).set_index("factor") if rows else None,
        )

    with section("38 plain vs incremental chi tiết"):
        if "mode" in fpairs:
            _, _, prs = fpairs["mode"]
            rows = [
                {
                    "config": ctx(la, "mode", lb_),
                    "time_plain": P.loc[:, la].sum(),
                    "time_inc": P.loc[:, lb_].sum(),
                    "total_h_plain": P[la].sum() / 3600,
                    "total_h_inc": P[lb_].sum() / 3600,
                }
                for la, lb_ in prs
            ]
            out.add(
                "38_plain_vs_inc_total",
                f"Tổng thời gian (timeout = {TL}s) plain vs incremental theo từng ngữ cảnh",
                pd.DataFrame(rows).set_index("config"),
                {"total_h_plain": "min", "total_h_inc": "min"},
            )
            labs = [ctx(la, "mode", lb_) for la, lb_ in prs]
            x = np.arange(len(prs))
            fig, ax = plt.subplots(figsize=(max(7, 1.2 * len(prs) + 2), 5))
            ax.bar(
                x - 0.2,
                [P[la].sum() / 3600 for la, _ in prs],
                0.4,
                label="plain",
                color="tab:blue",
            )
            ax.bar(
                x + 0.2,
                [P[lb_].sum() / 3600 for _, lb_ in prs],
                0.4,
                label="incremental",
                color="tab:orange",
            )
            ax.set_xticks(x)
            ax.set_xticklabels(labs, rotation=30, ha="right", fontsize=7)
            ax.set_ylabel("Tổng thời gian (giờ)")
            ax.set_title("Plain vs incremental theo từng cấu hình còn lại")
            ax.legend()
            out.fig(
                fig, "plain_vs_incremental_total", "Tổng thời gian plain vs incremental"
            )

    # ======================= D. HIỆU NĂNG TỔNG QUÁT =======================
    with section("39 solved vs budget"):
        bud = [b for b in [0.1, 1, 10, 60, 300, 600, 1800, 3600] if b <= TL] + (
            [TL] if TL not in [0.1, 1, 10, 60, 300, 600, 1800, 3600] else []
        )
        tb = pd.DataFrame(
            {
                f"<= {b:g}s": [int((S[c] & (P[c] <= b)).sum()) for c in configs]
                for b in bud
            },
            index=configs,
        )
        tb.index.name = "config"
        out.add(
            "39_solved_vs_budget",
            "Số instance giải được trong từng ngân sách thời gian",
            tb,
            hl=(list(tb.columns), "max"),
        )
        fig, ax = plt.subplots(figsize=(9, 6))
        for c in configs:
            t = np.sort(df[(df.label == c) & df.solved]["wall"].to_numpy())
            ax.step(
                np.concatenate([[1e-2], t, [TL]]),
                np.concatenate([[0], np.arange(1, len(t) + 1), [len(t)]]),
                where="post",
                ls=lstyle[c],
                color=color[c],
                label=c,
            )
        ax.set_xscale("log")
        ax.set_xlabel("Ngân sách thời gian (s)")
        ax.set_ylabel("Số instance giải được")
        ax.legend(fontsize=6, ncol=max(2, int(np.ceil(n_cfg / 14))))
        ax.set_title("Solved vs time budget")
        out.fig(fig, "solved_vs_budget", "Solved vs time budget")
        fig, ax = plt.subplots(
            figsize=(max(6, 1.1 * len(bud) + 2), max(4, 0.4 * n_cfg + 1.5))
        )
        im = ax.imshow(tb.to_numpy(float), cmap="YlGn", aspect="auto")
        ax.set_xticks(range(tb.shape[1]))
        ax.set_xticklabels(tb.columns)
        ax.set_yticks(range(n_cfg))
        ax.set_yticklabels(configs, fontsize=7)
        ax.grid(False)
        for i in range(n_cfg):
            for j in range(tb.shape[1]):
                ax.text(j, i, int(tb.iloc[i, j]), ha="center", va="center", fontsize=7)
        ax.set_title("Heatmap số instance giải được theo ngân sách")
        out.fig(fig, "heatmap_solved_budget", "Heatmap solved x budget")

    with section("40 performance profile"):
        Ps = P.where(S, np.inf)
        ok = np.isfinite(Ps.min(axis=1))
        ratio = Ps[ok].div(Ps[ok].min(axis=1).clip(lower=1e-4), axis=0)
        taus = np.logspace(
            0,
            np.log10(
                max(10, min(1e4, np.nanmax(ratio.replace(np.inf, np.nan).to_numpy())))
            ),
            300,
        )
        fig, ax = plt.subplots(figsize=(9, 6))
        for c in configs:
            ax.step(
                taus,
                [(ratio[c] <= t).mean() for t in taus],
                where="post",
                ls=lstyle[c],
                color=color[c],
                label=c,
            )
        ax.set_xscale("log")
        ax.set_xlabel("τ (thời gian ≤ τ × tốt nhất)")
        ax.set_ylabel("Tỉ lệ instance")
        ax.set_title("Performance profile (Dolan–Moré)")
        ax.legend(fontsize=6, ncol=max(2, int(np.ceil(n_cfg / 14))))
        out.fig(fig, "performance_profile", "Performance profile")

    with section("41 bar tổng hợp"):
        fig, axs = plt.subplots(1, 3, figsize=(17, max(4, 0.35 * n_cfg + 1.5)))
        for ax, col, ttl in zip(
            axs,
            ["solved", "PAR2_mean", "SGM_s"],
            ["Số instance giải được", "PAR2 trung bình (s)", "SGM thời gian (s)"],
        ):
            s = summ_all[col].astype(float).sort_values(ascending=(col != "solved"))
            ax.barh(s.index, s.values, color=[color[c] for c in s.index])
            ax.set_title(ttl)
            ax.invert_yaxis()
            if col != "solved":
                ax.set_xscale("log")
            for i, v in enumerate(s.values):
                ax.text(v, i, f" {fmt(float(v))}", va="center", fontsize=7)
        out.fig(fig, "bar_summary", "Bar solved / PAR2 / SGM")
        s = summ_all[["sum_solved_s", "timeouts"]].astype(float).copy()
        s["pen"] = s["timeouts"] * TL
        s["total"] = s["sum_solved_s"] + s["pen"]
        s = s.sort_values("total", ascending=False)
        fig, ax = plt.subplots(figsize=(10, max(4, 0.4 * n_cfg + 1.5)))
        ax.barh(
            s.index,
            s["sum_solved_s"],
            color="#4a7fb5",
            label="thời gian instance giải được",
        )
        ax.barh(
            s.index,
            s["pen"],
            left=s["sum_solved_s"],
            color="#e07b7b",
            label=f"timeout × {TL:g}s",
        )
        for i, v in enumerate(s["total"].values):
            ax.text(v, i, f" {fmt(float(v))}", va="center", fontsize=7)
        ax.set_xlabel("Tổng thời gian (s)")
        ax.legend(fontsize=8)
        ax.set_title("Tổng thời gian giải (giải được + phạt timeout)")
        out.fig(fig, "bar_total_time", "Tổng thời gian")

    with section("42 phân phối thời gian"):
        q = (
            df.groupby("label")["wall_eff"]
            .describe(percentiles=[0.25, 0.5, 0.75, 0.9, 0.95])
            .reindex(configs)
        )
        out.add(
            "42_time_distribution",
            "Phân phối thời gian (timeout = TL)",
            q,
            {"mean": "min", "50%": "min", "75%": "min", "90%": "min"},
        )
        data = [
            np.log10(
                np.maximum(df[(df.label == c) & df.solved]["wall"].to_numpy(), 1e-4)
            )
            for c in configs
        ]
        fig, ax = plt.subplots(figsize=(max(8, 0.7 * n_cfg + 2), 6))
        ax.boxplot(data, showfliers=True)
        ax.set_xticks(range(1, n_cfg + 1))
        ax.set_xticklabels(configs, rotation=60, ha="right", fontsize=7)
        ax.set_ylabel("log10(thời gian s) - instance giải được")
        ax.set_title("Boxplot thời gian")
        out.fig(fig, "boxplot_time", "Boxplot thời gian")
        fams = fams_all[:4]
        fig, axs = plt.subplots(
            1, len(fams), figsize=(6 * len(fams), 5.5), squeeze=False
        )
        for ax, f in zip(axs[0], fams):
            dd = [
                np.log10(
                    np.maximum(
                        df[(df.label == c) & df.solved & (df.family == f)][
                            "wall"
                        ].to_numpy(),
                        1e-4,
                    )
                )
                for c in configs
            ]
            ax.boxplot([x if len(x) else [np.nan] for x in dd])
            ax.set_xticks(range(1, n_cfg + 1))
            ax.set_xticklabels(configs, rotation=70, ha="right", fontsize=6)
            ax.set_title(f"{f}")
        fig.suptitle("log10(thời gian) theo họ")
        out.fig(fig, "boxplot_time_by_family", "Boxplot theo họ")
        fig, ax = plt.subplots(figsize=(7, 5.5))
        for c in configs:
            t = np.sort(df[df.label == c]["wall_eff"].to_numpy())
            ax.step(
                t,
                np.arange(1, len(t) + 1) / len(t),
                where="post",
                color=color[c],
                ls=lstyle[c],
                label=c,
            )
        ax.set_xscale("log")
        ax.set_xlabel("Thời gian (s)")
        ax.set_ylabel("ECDF (timeout = TL)")
        ax.legend(fontsize=6, ncol=max(2, int(np.ceil(n_cfg / 14))))
        ax.set_title("ECDF thời gian")
        out.fig(fig, "ecdf_time", "ECDF thời gian")

    with section("43 heatmap thời gian instance khó"):
        top = list(med_t.sort_values(ascending=False).index[:60])
        H, Hs = P.loc[top], S.loc[top]
        fig, ax = plt.subplots(
            figsize=(max(8, 0.8 * n_cfg + 3), max(6, 0.25 * len(top) + 2))
        )
        im = ax.imshow(
            np.log10(np.maximum(H.to_numpy(float), 1e-4)),
            aspect="auto",
            cmap="RdYlGn_r",
        )
        ax.set_xticks(range(n_cfg))
        ax.set_xticklabels(configs, rotation=60, ha="right", fontsize=7)
        ax.set_yticks(range(len(top)))
        ax.set_yticklabels(top, fontsize=6)
        ax.grid(False)
        for i in range(len(top)):
            for j in range(n_cfg):
                v = H.iloc[i, j]
                if pd.notna(v):
                    ax.text(
                        j,
                        i,
                        "TO" if not Hs.iloc[i, j] else fmt(float(v)),
                        ha="center",
                        va="center",
                        fontsize=5,
                    )
        fig.colorbar(im, ax=ax, label="log10(s)", shrink=0.7)
        ax.set_title("Heatmap thời gian - 60 instance khó nhất (TO = timeout)")
        out.fig(fig, "heatmap_time_hard", "Heatmap thời gian instance khó")

    with section("44 timeout / trạng thái / instance khó nhất"):
        rows = [
            {
                "config": c,
                "n_unsolved": int((~S[c] & P[c].notna()).sum()),
                "instances": ", ".join(
                    i
                    for i in inst_order
                    if P.loc[i, c] == P.loc[i, c] and not S.loc[i, c]
                ),
            }
            for c in configs
        ]
        out.add(
            "44_unsolved_list",
            "Instance không giải tối ưu của từng cấu hình",
            pd.DataFrame(rows).set_index("config"),
            {"n_unsolved": "min"},
        )
        cnt = (~S & P.notna()).sum(axis=1)
        hardest = pd.DataFrame(
            {"n_configs_unsolved": cnt, "median_s": med_t, "best_s": best_t}
        ).join(meta[["family", "V", "E"]])
        hardest = hardest.sort_values(
            ["n_configs_unsolved", "median_s"], ascending=False
        ).head(25)
        out.add("44b_hardest_instances", "25 instance khó nhất", hardest)
        stt = (
            df.groupby(["label", "status"])
            .size()
            .unstack(fill_value=0)
            .reindex(configs)
        )
        out.add("44c_status_breakdown", "Phân bố status theo cấu hình", stt)
        fig, ax = plt.subplots(figsize=(10, max(4, 0.4 * n_cfg + 1.5)))
        stt.plot.barh(stacked=True, ax=ax, colormap="Set2", width=0.8)
        ax.invert_yaxis()
        ax.set_title("Status theo cấu hình")
        out.fig(fig, "status_breakdown", "Status breakdown")

    with section("45 VBS đóng góp"):
        vbs = P.where(S).min(axis=1).fillna(TL)
        vbs_par2 = np.where(P.where(S).min(axis=1).notna(), vbs, 2 * TL).mean()
        rows = []
        for c in configs:
            rest = [x for x in configs if x != c]
            if not rest:
                continue
            v2 = P[rest].where(S[rest]).min(axis=1)
            par = np.where(v2.notna(), v2, 2 * TL).mean()
            rows.append(
                {
                    "config": c,
                    "VBS_PAR2_without": par,
                    "delta_vs_full_VBS": par - vbs_par2,
                    "solved_unique": int((S[c] & ~S[rest].any(axis=1)).sum()),
                    "strictly_best_cnt": int(
                        (
                            P[c].where(S[c])
                            <= P[rest].where(S[rest]).min(axis=1).fillna(np.inf)
                        ).sum()
                    ),
                }
            )
        vt = (
            pd.DataFrame(rows)
            .set_index("config")
            .sort_values("delta_vs_full_VBS", ascending=False)
        )
        out.add(
            "45_vbs_contribution",
            f"Đóng góp vào VBS (PAR2 VBS đầy đủ = {vbs_par2:.2f}); delta lớn = cấu hình khó thay thế",
            vt,
            {
                "delta_vs_full_VBS": "max",
                "solved_unique": "max",
                "strictly_best_cnt": "max",
            },
        )
        fig, ax = plt.subplots(figsize=(8, max(4, 0.35 * len(vt) + 1.5)))
        ax.barh(vt.index, vt["delta_vs_full_VBS"], color=[color[c] for c in vt.index])
        ax.invert_yaxis()
        ax.set_title(
            "Tăng PAR2 của VBS nếu bỏ cấu hình này (giá trị càng lớn càng quan trọng)"
        )
        out.fig(fig, "vbs_contribution", "Đóng góp VBS")

    # ======================= E. KÍCH THƯỚC ENCODING / CONFLICTS / GAP =======================
    with section("46 kích thước encoding"):
        if Vp.notna().any().any() or Cp.notna().any().any():
            ex = meta.loc[inst_order, ["family", "V", "E"]]
            out.add(
                "46_vars_by_instance",
                "Số biến theo instance",
                ex.join(Vp),
                hl=(configs, "min"),
            )
            out.add(
                "46_clauses_by_instance",
                "Số mệnh đề theo instance",
                ex.join(Cp),
                hl=(configs, "min"),
            )
            sz = pd.DataFrame(
                {
                    "geo_mean_vars": [gmean(Vp[c]) for c in configs],
                    "geo_mean_clauses": [gmean(Cp[c]) for c in configs],
                    "max_clauses": [Cp[c].max() for c in configs],
                    "clauses_vs_ref": [
                        gmean(Cp[c] / Cp[ref]) if ref in Cp else np.nan for c in configs
                    ],
                },
                index=configs,
            )
            sz.index.name = "config"
            out.add(
                "46c_encoding_size",
                f"Kích thước encoding (clauses_vs_ref: tỉ lệ so với {ref}; <1: gọn hơn)",
                sz,
                {
                    "geo_mean_vars": "min",
                    "geo_mean_clauses": "min",
                    "max_clauses": "min",
                    "clauses_vs_ref": "min",
                },
            )
            fig, axs = plt.subplots(1, 3, figsize=(17, max(4, 0.35 * n_cfg + 1.5)))
            for ax, col, ttl in zip(
                axs[:2],
                ["geo_mean_vars", "geo_mean_clauses"],
                ["Số biến (geo-mean)", "Số mệnh đề (geo-mean)"],
            ):
                s = sz[col].dropna()
                ax.barh(s.index, s.values, color=[color[c] for c in s.index])
                ax.set_xscale("log")
                ax.invert_yaxis()
                ax.set_title(ttl)
            for c in configs:
                if np.isfinite(sz.loc[c, "geo_mean_clauses"]) and c in summ_all.index:
                    axs[2].scatter(
                        sz.loc[c, "geo_mean_clauses"],
                        summ_all.loc[c, "PAR2_mean"],
                        color=color[c],
                        marker=mark[c],
                        s=60,
                    )
                    axs[2].annotate(
                        c,
                        (sz.loc[c, "geo_mean_clauses"], summ_all.loc[c, "PAR2_mean"]),
                        fontsize=6,
                    )
            axs[2].set_xscale("log")
            axs[2].set_xlabel("clauses (geo-mean)")
            axs[2].set_ylabel("PAR2")
            axs[2].set_title("Trade-off: kích thước vs PAR2")
            out.fig(fig, "bar_encoding_size", "Kích thước encoding và trade-off")
            fig, axs = plt.subplots(1, 2, figsize=(15, 6))
            for ax, col in zip(axs, ["clauses", "vars"]):
                for c in configs:
                    d = df[(df.label == c) & df.solved]
                    ax.scatter(
                        d[col],
                        d["wall"],
                        s=10,
                        color=color[c],
                        label=c,
                        alpha=0.7,
                        marker=mark[c],
                    )
                ax.set_xscale("log")
                ax.set_yscale("log")
                ax.set_xlabel(col)
                ax.set_ylabel("Thời gian (s)")
            axs[0].legend(fontsize=6, ncol=max(2, int(np.ceil(n_cfg / 14))))
            out.fig(fig, "scatter_size_vs_time", "Kích thước vs thời gian")

    with section("47 encode vs solve + conflicts"):
        es = df.dropna(subset=["encoding_time", "solving_time"], how="all")
        if len(es):
            et = (
                es.groupby("label")
                .agg(
                    sum_encoding_s=("encoding_time", "sum"),
                    sum_solving_s=("solving_time", "sum"),
                    avg_conflicts=("conflicts", "mean"),
                    max_conflicts=("conflicts", "max"),
                )
                .reindex(configs)
                .dropna(how="all")
            )
            et["encoding_share_%"] = (
                100
                * et["sum_encoding_s"]
                / (et["sum_encoding_s"] + et["sum_solving_s"])
            )
            out.add(
                "47_encoding_vs_solving",
                "Tổng thời gian encode vs solve và conflicts",
                et,
            )
            fig, ax = plt.subplots(figsize=(9, max(3, 0.5 * len(et) + 1.5)))
            et[["sum_encoding_s", "sum_solving_s"]].plot.barh(
                stacked=True, ax=ax, color=["#f2a65a", "#4a7fb5"]
            )
            ax.invert_yaxis()
            ax.set_title("Tổng thời gian encode vs solve")
            out.fig(fig, "stacked_encoding_vs_solving", "Encode vs solve")
        if Kp.notna().any().any():
            out.add(
                "48_conflicts_by_instance",
                "Số conflicts theo instance",
                meta.loc[inst_order, ["family", "V", "E"]].join(Kp),
                hl=(configs, "min"),
            )
            kc = pd.DataFrame(
                {
                    "geo_mean_conflicts": [gmean(Kp[c]) for c in configs],
                    "median_conflicts": [Kp[c].median() for c in configs],
                },
                index=configs,
            ).dropna(how="all")
            out.add(
                "48b_conflicts_summary",
                "Tóm tắt conflicts",
                kc,
                {"geo_mean_conflicts": "min"},
            )

    with section("49 gap UB/LB + kiểm tra tính đúng"):
        UB = (
            df.assign(ubv=df["ub"].fillna(df["span"]))
            .pivot_table(
                index="instance", columns="label", values="ubv", aggfunc="first"
            )
            .reindex(index=inst_order, columns=configs)
        )
        if UB.notna().any().any():
            best_ub = UB.min(axis=1)
            gap = (UB.sub(best_ub, axis=0)).div(
                best_ub.replace(0, np.nan), axis=0
            ) * 100
            gt = pd.DataFrame(
                {
                    "mean_gap_to_best_UB_%": gap.mean(),
                    "max_gap_%": gap.max(),
                    "reach_best_UB": (UB.eq(best_ub, axis=0)).sum(),
                    "n_with_UB": UB.notna().sum(),
                }
            ).reindex(configs)
            out.add(
                "49_ub_gap_vs_best",
                "Khoảng cách UB của từng cấu hình so với UB tốt nhất tìm được (%)",
                gt,
                {"mean_gap_to_best_UB_%": "min", "reach_best_UB": "max"},
            )
            fig, ax = plt.subplots(figsize=(8, max(4, 0.35 * n_cfg + 1.5)))
            ax.barh(
                gt.index,
                gt["mean_gap_to_best_UB_%"].fillna(0),
                color=[color[c] for c in gt.index],
            )
            ax.invert_yaxis()
            ax.set_title("Gap UB trung bình so với UB tốt nhất (%)")
            out.fig(fig, "bar_ub_gap", "Gap UB")
        un = df[(~df.solved) & df["lb"].notna() & df["ub"].notna()].copy()
        if len(un):
            un["gap"] = 100 * (un["ub"] - un["lb"]) / un["ub"].replace(0, np.nan)
            out.add(
                "49b_final_gap_unsolved",
                "Gap (ub-lb)/ub (%) trên instance chưa giải",
                un.groupby("label")["gap"]
                .agg(["count", "mean", "median", "max"])
                .reindex(configs)
                .dropna(how="all"),
            )
        sp_ = df[df.solved].pivot_table(
            index="instance", columns="label", values="span", aggfunc="first"
        )
        bad = sp_[sp_.nunique(axis=1) > 1]
        chk = (
            pd.DataFrame(
                {
                    "kết quả": [
                        "Không có sai khác span giữa các cấu hình trên các instance giải tối ưu → OK"
                    ]
                }
            )
            if bad.empty
            else bad
        )
        out.add(
            "50_check_span_consistency",
            "Kiểm tra tính đúng: span tối ưu phải giống nhau giữa các solver",
            chk,
        )
        out.add(
            "51_span_by_instance",
            "Span theo instance",
            meta.loc[
                sp_.reindex(inst_order).dropna(how="all").index, ["family", "V", "E"]
            ].join(sp_),
            png=False,
        )

    with section("52 cactus data"):
        cd = pd.DataFrame(
            {
                c: pd.Series(
                    np.sort(df[(df.label == c) & df.solved]["wall"].to_numpy())
                )
                for c in configs
            }
        )
        cd.index = cd.index + 1
        cd.index.name = "k-th solved"
        out.add("52_cactus_data", "Dữ liệu cactus", cd, png=False)

    with section("xuất Excel + INDEX"):
        xl = outdir / "BCM_tables.xlsx"
        out.excel(xl)
        with open(outdir / "INDEX.md", "w", encoding="utf-8") as fh:
            fh.write("# BCM analysis index\n\n## Tables\n")
            for n, t in out.tables.items():
                fh.write(f"- `{n}` - {t['title']}\n")
            fh.write("\n## Charts\n")
            for n, t in out.charts:
                fh.write(f"- `charts/{n}.png` - {t}\n")
        print(f"\nXong. Kết quả trong: {outdir.resolve()}")
        print(
            f"  - Excel: {xl.name} ({len(out.tables)} sheet + INDEX) | {len(out.charts)} đồ thị | INDEX.md"
        )
        with pd.option_context("display.width", 200, "display.max_columns", 30):
            print(
                summ_all[
                    [
                        "n_inst",
                        "solved",
                        "timeouts",
                        "PAR2_mean",
                        "SGM_s",
                        "median_s",
                        "sum_solved_s",
                    ]
                ].round(3)
            )
        fm = out.tables.get("31_factor_marginal", {}).get("df")
        if fm is not None and len(fm) and "geo_speedup_SGM" in fm.columns:
            print("\n=== Hiệu ứng từng yếu tố (speedup>1: giá trị B tốt hơn A) ===")
            print(
                fm[
                    [
                        "A→B",
                        "n_pairs",
                        "geo_speedup_SGM",
                        "geo_speedup_hard",
                        "sign_p_total",
                    ]
                ].round(3)
            )

    if FAILED:
        print(f"\n[!] {len(FAILED)} phần bị bỏ qua: " + "; ".join(FAILED))
    else:
        print("\nTất cả các phần đều chạy thành công.")


if __name__ == "__main__":
    main()
