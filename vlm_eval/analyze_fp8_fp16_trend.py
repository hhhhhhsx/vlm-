import argparse
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from openpyxl import load_workbook


@dataclass
class TrendResult:
    n_total: int
    n_valid: int
    n_mismatch: int
    mismatch_rate: float
    spearman_rho: Optional[float]
    spearman_p: Optional[float]
    first_bin_rate: Optional[float]
    last_bin_rate: Optional[float]
    delta_rate: Optional[float]
    slope_per_10k: Optional[float]
    min_bin_rate: Optional[float]
    max_bin_rate: Optional[float]
    conclusion: str


@dataclass
class BinStats:
    centers: List[float]
    rates: List[float]
    ci_lo: List[float]
    ci_hi: List[float]
    meta: List[Tuple[int, float, float, int]]


def _col_letter_to_index(letter: str) -> int:
    s = letter.strip().upper()
    if not s or any(not ("A" <= ch <= "Z") for ch in s):
        raise ValueError(f"invalid column letter: {letter}")
    v = 0
    for ch in s:
        v = v * 26 + (ord(ch) - ord("A") + 1)
    return v


def _looks_true(v: object) -> Optional[bool]:
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if math.isnan(v) if isinstance(v, float) else False:
            return None
        if v == 1:
            return True
        if v == 0:
            return False
        return None
    s = str(v).strip().lower()
    if not s:
        return None
    true_set = {"是", "一致", "true", "t", "yes", "y", "1", "ok", "same"}
    false_set = {"否", "不一致", "false", "f", "no", "n", "0", "diff", "different"}
    if s in true_set:
        return True
    if s in false_set:
        return False
    if "不一致" in s or "不相同" in s:
        return False
    if "一致" in s or "相同" in s:
        return True
    return None


def _parse_image_index_to_float(v: object) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(v, float) and math.isnan(v):
            return None
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    name = s
    lower = name.lower()
    for ext in (".png", ".jpg", ".jpeg"):
        if lower.endswith(ext):
            name = name[: -len(ext)]
            break
    if "." in name:
        left, right = name.split(".", 1)
        if left.isdigit() and right.isdigit():
            try:
                return float(f"{int(left)}.{right}")
            except Exception:
                return None
    if name.isdigit():
        try:
            return float(int(name))
        except Exception:
            return None
    return None


def _find_col_by_header(headers: Sequence[object], candidates: Sequence[str]) -> Optional[int]:
    norm_headers: List[str] = []
    for h in headers:
        s = "" if h is None else str(h)
        norm_headers.append(s.strip().replace(" ", ""))
    cand_norm = [c.strip().replace(" ", "") for c in candidates if c.strip()]
    for i, h in enumerate(norm_headers, start=1):
        if not h:
            continue
        for c in cand_norm:
            if h == c:
                return i
    for i, h in enumerate(norm_headers, start=1):
        if not h:
            continue
        for c in cand_norm:
            if c and c in h:
                return i
    return None


def _iter_rows_values(ws, min_row: int, max_col: int) -> Iterable[Tuple[object, ...]]:
    for row in ws.iter_rows(min_row=min_row, max_col=max_col, values_only=True):
        yield tuple(row)


def _moving_average_binary(y: np.ndarray, window: int) -> Tuple[np.ndarray, np.ndarray]:
    if window <= 1 or window > y.size:
        x = np.arange(1, y.size + 1)
        return x, y.astype(float)
    kernel = np.ones(window, dtype=float) / float(window)
    ma = np.convolve(y.astype(float), kernel, mode="valid")
    x = np.arange(window, y.size + 1)
    return x, ma


def _moving_average_float(y: np.ndarray, window: int) -> Tuple[np.ndarray, np.ndarray]:
    if window <= 1 or window > y.size:
        x = np.arange(1, y.size + 1)
        return x, y.astype(float)
    kernel = np.ones(window, dtype=float) / float(window)
    ma = np.convolve(y.astype(float), kernel, mode="valid")
    x = np.arange(window, y.size + 1)
    return x, ma


def _quantile_bins(x: np.ndarray, n_bins: int) -> List[np.ndarray]:
    if n_bins <= 1:
        return [np.arange(x.size)]
    q = np.linspace(0.0, 1.0, n_bins + 1)
    edges = np.quantile(x, q)
    edges[0] = -np.inf
    edges[-1] = np.inf
    bins: List[np.ndarray] = []
    for i in range(n_bins):
        lo, hi = edges[i], edges[i + 1]
        idx = np.where((x > lo) & (x <= hi))[0]
        if idx.size > 0:
            bins.append(idx)
    return bins


def _wilson_ci(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2 * n)) / denom
    half = (z / denom) * math.sqrt((p * (1 - p) / n) + (z * z) / (4 * n * n))
    lo = max(0.0, center - half)
    hi = min(1.0, center + half)
    return (lo, hi)


def analyze_trend(
    x: np.ndarray,
    mismatch: np.ndarray,
    bins: int,
) -> TrendResult:
    n_total = int(x.size)
    n_mismatch = int(mismatch.sum())
    mismatch_rate = float(n_mismatch / n_total) if n_total else 0.0

    spearman_rho: Optional[float] = None
    spearman_p: Optional[float] = None
    try:
        from scipy.stats import spearmanr

        r = spearmanr(x, mismatch)
        spearman_rho = float(r.correlation) if r.correlation is not None else None
        spearman_p = float(r.pvalue) if r.pvalue is not None else None
    except Exception:
        pass

    bin_idxs = _quantile_bins(x, bins)
    bin_centers: List[float] = []
    bin_rates: List[float] = []
    for idx in bin_idxs:
        bx = x[idx]
        by = mismatch[idx]
        n = int(by.size)
        if n <= 0:
            continue
        bin_centers.append(float(np.median(bx)))
        bin_rates.append(float(by.sum() / n))

    first_bin_rate = float(bin_rates[0]) if bin_rates else None
    last_bin_rate = float(bin_rates[-1]) if bin_rates else None
    delta_rate = (last_bin_rate - first_bin_rate) if (first_bin_rate is not None and last_bin_rate is not None) else None
    min_bin_rate = float(min(bin_rates)) if bin_rates else None
    max_bin_rate = float(max(bin_rates)) if bin_rates else None

    slope_per_10k: Optional[float] = None
    if len(bin_centers) >= 3:
        try:
            from scipy.stats import linregress

            lr = linregress(np.array(bin_centers, dtype=float), np.array(bin_rates, dtype=float))
            slope_per_10k = float(lr.slope * 10000.0)
        except Exception:
            pass

    conclusion = "差异率整体无单调上升趋势，存在明显分段波动"
    if spearman_rho is not None and slope_per_10k is not None:
        rho = float(spearman_rho)
        slope = float(slope_per_10k)
        if abs(rho) < 0.03 and abs(slope) < 0.5:
            conclusion = "差异率整体稳定，未观察到随数据量增加而系统性变大或变小的趋势"
        elif rho > 0 and slope > 0:
            conclusion = "差异率随数据量增加整体略有上升（相关较弱，但趋势方向一致），同时存在分段波动"
        elif rho < 0 and slope < 0:
            conclusion = "差异率随数据量增加整体略有下降（相关较弱，但趋势方向一致），同时存在分段波动"

    return TrendResult(
        n_total=n_total,
        n_valid=n_total,
        n_mismatch=n_mismatch,
        mismatch_rate=mismatch_rate,
        spearman_rho=spearman_rho,
        spearman_p=spearman_p,
        first_bin_rate=first_bin_rate,
        last_bin_rate=last_bin_rate,
        delta_rate=delta_rate,
        slope_per_10k=slope_per_10k,
        min_bin_rate=min_bin_rate,
        max_bin_rate=max_bin_rate,
        conclusion=conclusion,
    )


def compute_bin_stats(x: np.ndarray, mismatch: np.ndarray, bins: int) -> BinStats:
    bin_idxs = _quantile_bins(x, bins)
    centers: List[float] = []
    rates: List[float] = []
    ci_lo: List[float] = []
    ci_hi: List[float] = []
    meta: List[Tuple[int, float, float, int]] = []
    for idx in bin_idxs:
        bx = x[idx]
        by = mismatch[idx]
        n = int(by.size)
        k = int(by.sum())
        if n <= 0:
            continue
        centers.append(float(np.median(bx)))
        r = float(k / n)
        lo, hi = _wilson_ci(k, n)
        rates.append(r)
        ci_lo.append(lo)
        ci_hi.append(hi)
        meta.append((len(meta), float(np.min(bx)), float(np.max(bx)), n))
    return BinStats(centers=centers, rates=rates, ci_lo=ci_lo, ci_hi=ci_hi, meta=meta)


def plot_three_panel_trend(
    *,
    out_png: Path,
    window: int,
    bins: int,
    cum_rate: np.ndarray,
    roll_x: np.ndarray,
    roll_rate: np.ndarray,
    bin_stats: BinStats,
    title_prefix: str,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    preferred_fonts = ["Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC", "Arial Unicode MS"]
    available = {f.name for f in font_manager.fontManager.ttflist}
    for fn in preferred_fonts:
        if fn in available:
            plt.rcParams["font.sans-serif"] = [fn]
            break
    plt.rcParams["axes.unicode_minus"] = False

    fig = plt.figure(figsize=(12, 10))

    ax1 = plt.subplot(3, 1, 1)
    ax1.plot(np.arange(1, cum_rate.size + 1), cum_rate, linewidth=1.5)
    ax1.set_title(f"{title_prefix}：累计差异率（不一致占比）随样本量变化")
    ax1.set_xlabel("样本量 N（按趋势排序后累计）")
    ax1.set_ylabel("累计差异率")
    ax1.grid(True, alpha=0.25)

    ax2 = plt.subplot(3, 1, 2)
    ax2.plot(roll_x, roll_rate, linewidth=1.5, color="#d97706")
    ax2.set_title(f"{title_prefix}：滚动差异率（窗口={int(window)}）")
    ax2.set_xlabel("样本量 N（按趋势排序后）")
    ax2.set_ylabel("滚动差异率")
    ax2.grid(True, alpha=0.25)

    ax3 = plt.subplot(3, 1, 3)
    if bin_stats.centers:
        ax3.plot(bin_stats.centers, bin_stats.rates, marker="o", linewidth=1.5, color="#2563eb")
        ax3.fill_between(bin_stats.centers, bin_stats.ci_lo, bin_stats.ci_hi, color="#93c5fd", alpha=0.35, linewidth=0)
    ax3.set_title(f"{title_prefix}：分箱差异率（等频分箱={int(bins)}，阴影为95%CI）")
    ax3.set_xlabel("趋势横轴（x）分箱中心")
    ax3.set_ylabel("分箱差异率")
    ax3.grid(True, alpha=0.25)

    fig.tight_layout()
    fig.savefig(out_png, dpi=160)
    plt.close(fig)


def plot_accuracy_compare(
    *,
    out_png: Path,
    window: int,
    bins: int,
    fp16: np.ndarray,
    fp8: np.ndarray,
    x: np.ndarray,
    title_prefix: str,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    preferred_fonts = ["Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC", "Arial Unicode MS"]
    available = {f.name for f in font_manager.fontManager.ttflist}
    for fn in preferred_fonts:
        if fn in available:
            plt.rcParams["font.sans-serif"] = [fn]
            break
    plt.rcParams["axes.unicode_minus"] = False

    fp16 = fp16.astype(float)
    fp8 = fp8.astype(float)

    cum_fp16 = np.cumsum(fp16) / np.arange(1, fp16.size + 1)
    cum_fp8 = np.cumsum(fp8) / np.arange(1, fp8.size + 1)

    roll_x, roll_fp16 = _moving_average_float(fp16, window=int(window))
    _, roll_fp8 = _moving_average_float(fp8, window=int(window))

    fp16_bins = compute_bin_stats(x, fp16.astype(int), bins=int(bins))
    fp8_bins = compute_bin_stats(x, fp8.astype(int), bins=int(bins))

    fig = plt.figure(figsize=(12, 10))

    ax1 = plt.subplot(3, 1, 1)
    ax1.plot(np.arange(1, cum_fp16.size + 1), cum_fp16, linewidth=1.6, label="fp16精确率", color="#2563eb")
    ax1.plot(np.arange(1, cum_fp8.size + 1), cum_fp8, linewidth=1.6, label="fp8精确率", color="#16a34a")
    ax1.set_title(f"{title_prefix}：累计精确率随样本量变化")
    ax1.set_xlabel("样本量 N（按趋势排序后累计）")
    ax1.set_ylabel("累计精确率")
    ax1.grid(True, alpha=0.25)
    ax1.legend(loc="best")

    ax2 = plt.subplot(3, 1, 2)
    ax2.plot(roll_x, roll_fp16, linewidth=1.6, label="fp16精确率", color="#2563eb")
    ax2.plot(roll_x, roll_fp8, linewidth=1.6, label="fp8精确率", color="#16a34a")
    ax2.set_title(f"{title_prefix}：滚动精确率（窗口={int(window)}）")
    ax2.set_xlabel("样本量 N（按趋势排序后）")
    ax2.set_ylabel("滚动精确率")
    ax2.grid(True, alpha=0.25)
    ax2.legend(loc="best")

    ax3 = plt.subplot(3, 1, 3)
    if fp16_bins.centers:
        ax3.plot(fp16_bins.centers, fp16_bins.rates, marker="o", linewidth=1.6, label="fp16精确率", color="#2563eb")
        ax3.fill_between(fp16_bins.centers, fp16_bins.ci_lo, fp16_bins.ci_hi, color="#93c5fd", alpha=0.25, linewidth=0)
    if fp8_bins.centers:
        ax3.plot(fp8_bins.centers, fp8_bins.rates, marker="o", linewidth=1.6, label="fp8精确率", color="#16a34a")
        ax3.fill_between(fp8_bins.centers, fp8_bins.ci_lo, fp8_bins.ci_hi, color="#86efac", alpha=0.20, linewidth=0)
    ax3.set_title(f"{title_prefix}：分箱精确率（等频分箱={int(bins)}，阴影为95%CI）")
    ax3.set_xlabel("趋势横轴（x）分箱中心")
    ax3.set_ylabel("分箱精确率")
    ax3.grid(True, alpha=0.25)
    ax3.legend(loc="best")

    fig.tight_layout()
    fig.savefig(out_png, dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="分析FP8 vs FP16一致性差异率随数据量变化的趋势，并绘图输出报告")
    parser.add_argument(
        "--xlsx",
        default=r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\qwen3板端推理结果对比_20260127.xlsx",
        help="输入xlsx路径",
    )
    parser.add_argument("--sheet", default="测试结果", help="工作表名称（默认 测试结果）")
    parser.add_argument("--consistency-col", default="G", help="一致性列（字母，如 G；或写表头名关键词）")
    parser.add_argument("--fp16-exact-col", default="H", help="fp16精确值列（默认 H；或写表头名关键词）")
    parser.add_argument("--fp8-exact-col", default="I", help="fp8精确值列（默认 I；或写表头名关键词）")
    parser.add_argument("--x-col", default="row", help="趋势横轴：row(默认) / image_index / 或任意表头名关键词")
    parser.add_argument("--window", type=int, default=500, help="滚动窗口大小（默认500）")
    parser.add_argument("--bins", type=int, default=20, help="分箱数量（默认20，等频分箱）")
    parser.add_argument("--outdir", default=None, help="输出目录（默认同级生成 fp8_fp16_trend_out）")
    parser.add_argument("--top-bags", type=int, default=10, help="输出样本量最大的topN bag统计（默认10）")
    args = parser.parse_args()

    xlsx_path = Path(args.xlsx)
    if not xlsx_path.exists():
        raise FileNotFoundError(str(xlsx_path))

    out_dir = Path(args.outdir) if args.outdir else (xlsx_path.parent / "fp8_fp16_trend_out")
    out_dir.mkdir(parents=True, exist_ok=True)

    wb = load_workbook(xlsx_path, data_only=True)
    if args.sheet not in wb.sheetnames:
        raise RuntimeError(f"sheet not found: {args.sheet}, available: {wb.sheetnames}")
    ws = wb[args.sheet]

    max_col = int(ws.max_column)
    max_row = int(ws.max_row)
    headers = [ws.cell(row=1, column=c).value for c in range(1, max_col + 1)]

    consistency_col_idx: Optional[int] = None
    s = str(args.consistency_col).strip()
    if s and all(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in s):
        try:
            consistency_col_idx = _col_letter_to_index(s)
        except Exception:
            consistency_col_idx = None
    if consistency_col_idx is None:
        consistency_col_idx = _find_col_by_header(headers, [s, "是否一致", "一致性", "fp8_fp16是否一致"])
    if not consistency_col_idx or not (1 <= consistency_col_idx <= max_col):
        raise RuntimeError("无法定位一致性列，请用 --consistency-col 传列字母(如 G) 或表头关键词")

    x_col_idx: Optional[int] = None
    x_mode = str(args.x_col).strip()
    if x_mode.lower() == "row":
        x_col_idx = None
    else:
        x_col_idx = _find_col_by_header(headers, [x_mode])
        if x_col_idx is None:
            if x_mode and all(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in x_mode):
                try:
                    x_col_idx = _col_letter_to_index(x_mode)
                except Exception:
                    x_col_idx = None

    bag_col_idx = _find_col_by_header(headers, ["bag_name", "bag", "bagname"])
    image_col_idx = _find_col_by_header(headers, ["image_index", "image", "png", "frame"])

    fp16_exact_col_idx: Optional[int] = None
    fp16_s = str(args.fp16_exact_col).strip()
    if fp16_s and all(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in fp16_s):
        try:
            fp16_exact_col_idx = _col_letter_to_index(fp16_s)
        except Exception:
            fp16_exact_col_idx = None
    if fp16_exact_col_idx is None:
        fp16_exact_col_idx = _find_col_by_header(headers, [fp16_s, "fp16精确值", "fp16精确", "fp16精"])

    fp8_exact_col_idx: Optional[int] = None
    fp8_s = str(args.fp8_exact_col).strip()
    if fp8_s and all(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in fp8_s):
        try:
            fp8_exact_col_idx = _col_letter_to_index(fp8_s)
        except Exception:
            fp8_exact_col_idx = None
    if fp8_exact_col_idx is None:
        fp8_exact_col_idx = _find_col_by_header(headers, [fp8_s, "fp8精确值", "fp8精确", "fp8精"])

    rows = _iter_rows_values(ws, min_row=2, max_col=max_col)
    x_vals: List[float] = []
    mismatch_vals: List[int] = []
    bag_vals: List[str] = []
    acc_x_vals: List[float] = []
    fp16_ok_vals: List[int] = []
    fp8_ok_vals: List[int] = []
    acc_bag_vals: List[str] = []

    row_i = 0
    for row in rows:
        row_i += 1
        c_raw = row[consistency_col_idx - 1] if consistency_col_idx - 1 < len(row) else None
        is_same = _looks_true(c_raw)
        if is_same is None:
            continue
        mismatch = 0 if is_same else 1

        x_val: Optional[float] = None
        if x_col_idx is not None:
            raw = row[x_col_idx - 1] if x_col_idx - 1 < len(row) else None
            x_val = _parse_image_index_to_float(raw)
            if x_val is None and isinstance(raw, (int, float)) and not isinstance(raw, bool):
                x_val = float(raw)
        elif image_col_idx is not None and str(args.x_col).strip().lower() == "image_index":
            raw = row[image_col_idx - 1] if image_col_idx - 1 < len(row) else None
            x_val = _parse_image_index_to_float(raw)
        if x_val is None:
            x_val = float(row_i)

        bag = ""
        if bag_col_idx is not None:
            v = row[bag_col_idx - 1] if bag_col_idx - 1 < len(row) else None
            bag = "" if v is None else str(v)

        x_vals.append(x_val)
        mismatch_vals.append(mismatch)
        bag_vals.append(bag)

        if fp16_exact_col_idx and fp8_exact_col_idx and (1 <= fp16_exact_col_idx <= max_col) and (1 <= fp8_exact_col_idx <= max_col):
            fp16_raw = row[fp16_exact_col_idx - 1] if fp16_exact_col_idx - 1 < len(row) else None
            fp8_raw = row[fp8_exact_col_idx - 1] if fp8_exact_col_idx - 1 < len(row) else None
            fp16_ok = _looks_true(fp16_raw)
            fp8_ok = _looks_true(fp8_raw)
            if fp16_ok is not None and fp8_ok is not None:
                acc_x_vals.append(x_val)
                fp16_ok_vals.append(1 if fp16_ok else 0)
                fp8_ok_vals.append(1 if fp8_ok else 0)
                acc_bag_vals.append(bag)

    if not x_vals:
        raise RuntimeError("没有读取到可用的一致性数据（请检查G列是否有值）")

    x_arr = np.array(x_vals, dtype=float)
    y_arr = np.array(mismatch_vals, dtype=int)
    order = np.argsort(x_arr, kind="mergesort")
    x_arr = x_arr[order]
    y_arr = y_arr[order]
    bag_vals = [bag_vals[i] for i in order.tolist()]

    cum_rate = np.cumsum(y_arr) / np.arange(1, y_arr.size + 1)
    roll_x, roll_rate = _moving_average_binary(y_arr, window=int(args.window))
    bin_stats = compute_bin_stats(x_arr, y_arr, bins=int(args.bins))
    tr = analyze_trend(x_arr, y_arr, bins=int(args.bins))

    overall_png = out_dir / "overall_trend.png"
    plot_three_panel_trend(
        out_png=overall_png,
        window=int(args.window),
        bins=int(args.bins),
        cum_rate=cum_rate,
        roll_x=roll_x,
        roll_rate=roll_rate,
        bin_stats=bin_stats,
        title_prefix="一致性(G列)",
    )

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    preferred_fonts = ["Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC", "Arial Unicode MS"]
    available = {f.name for f in font_manager.fontManager.ttflist}
    for fn in preferred_fonts:
        if fn in available:
            plt.rcParams["font.sans-serif"] = [fn]
            break
    plt.rcParams["axes.unicode_minus"] = False

    bag_stats: Dict[str, Tuple[int, int]] = {}
    for bag, m in zip(bag_vals, y_arr.tolist()):
        if bag not in bag_stats:
            bag_stats[bag] = (0, 0)
        n, k = bag_stats[bag]
        bag_stats[bag] = (n + 1, k + int(m))
    bag_rows = []
    for bag, (n, k) in bag_stats.items():
        if not bag:
            continue
        bag_rows.append((bag, n, k, (k / n if n else 0.0)))
    bag_rows.sort(key=lambda x: x[1], reverse=True)
    top_n = int(args.top_bags)
    top_rows = bag_rows[:top_n] if top_n > 0 else []

    if top_rows:
        labels = [b[:18] + "…" if len(b) > 18 else b for (b, _, _, _) in top_rows]
        rates = [r for (_, _, _, r) in top_rows]
        counts = [n for (_, n, _, _) in top_rows]

        fig2 = plt.figure(figsize=(12, 5))
        ax = plt.gca()
        y_pos = np.arange(len(labels))
        bars = ax.bar(y_pos, rates, color="#16a34a")
        ax.set_xticks(y_pos)
        ax.set_xticklabels(labels, rotation=30, ha="right")
        ax.set_ylabel("差异率")
        ax.set_title(f"样本量最大的Top{len(labels)}个bag差异率（条内为样本数）")
        ax.set_ylim(0.0, max(0.02, float(max(rates) * 1.2)))
        for b, n in zip(bars, counts):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height(), str(n), ha="center", va="bottom", fontsize=9)
        fig2.tight_layout()
        bag_png = out_dir / "bag_mismatch_top.png"
        fig2.savefig(bag_png, dpi=160)
        plt.close(fig2)

    report_md = out_dir / "report.md"
    lines: List[str] = []
    lines.append("# FP8 vs FP16 差异率趋势分析")
    lines.append("")
    lines.append(f"- 输入文件：{xlsx_path.name}")
    lines.append(f"- sheet：{args.sheet}")
    lines.append(f"- 一致性列：{args.consistency_col}（解析到第{consistency_col_idx}列，表头={headers[consistency_col_idx-1]!r}）")
    lines.append(f"- 趋势横轴：{args.x_col}")
    lines.append("")
    lines.append("## 基本统计")
    lines.append(f"- 总行数（含表头）：{max_row}")
    lines.append(f"- 可用样本数：{tr.n_valid}")
    lines.append(f"- 不一致样本数：{tr.n_mismatch}")
    lines.append(f"- 总体差异率：{tr.mismatch_rate:.4%}")
    lines.append("")
    lines.append("## 趋势指标")
    if tr.first_bin_rate is not None and tr.last_bin_rate is not None and tr.delta_rate is not None:
        lines.append(f"- 分箱首段差异率：{tr.first_bin_rate:.4%}")
        lines.append(f"- 分箱末段差异率：{tr.last_bin_rate:.4%}")
        lines.append(f"- 首末差异（末-首）：{tr.delta_rate:+.4%}")
    if tr.min_bin_rate is not None and tr.max_bin_rate is not None:
        lines.append(f"- 分箱最小差异率：{tr.min_bin_rate:.4%}")
        lines.append(f"- 分箱最大差异率：{tr.max_bin_rate:.4%}")
        lines.append(f"- 分箱波动幅度（max-min）：{(tr.max_bin_rate - tr.min_bin_rate):.4%}")
    if tr.slope_per_10k is not None:
        lines.append(f"- 分箱线性斜率（每增加1万样本的差异率变化）：{tr.slope_per_10k:+.4%}")
    if tr.spearman_rho is not None and tr.spearman_p is not None:
        lines.append(f"- Spearman相关：rho={tr.spearman_rho:+.4f}, p={tr.spearman_p:.3g}")
    if bin_stats.rates:
        ranked = sorted(
            [
                (
                    i,
                    float(bin_stats.rates[i]),
                    float(bin_stats.ci_lo[i]),
                    float(bin_stats.ci_hi[i]),
                    bin_stats.meta[i][1],
                    bin_stats.meta[i][2],
                    bin_stats.meta[i][3],
                )
                for i in range(len(bin_stats.rates))
            ],
            key=lambda x: x[1],
            reverse=True,
        )
        top_bins = ranked[:3]
        bottom_bins = list(reversed(ranked[-3:])) if len(ranked) >= 3 else []
        lines.append("")
        lines.append("### 差异率最高/最低的分段（按分箱统计）")
        if top_bins:
            lines.append("- 最高分段：")
            for i, rate, lo, hi, x_min, x_max, n in top_bins:
                lines.append(f"  - bin#{i+1}: rate={rate:.2%} (95%CI {lo:.2%}~{hi:.2%}), x∈[{x_min:.0f},{x_max:.0f}], n={n}")
        if bottom_bins:
            lines.append("- 最低分段：")
            for i, rate, lo, hi, x_min, x_max, n in bottom_bins:
                lines.append(f"  - bin#{i+1}: rate={rate:.2%} (95%CI {lo:.2%}~{hi:.2%}), x∈[{x_min:.0f},{x_max:.0f}], n={n}")
    lines.append("")
    lines.append("## 结论")
    lines.append(f"- {tr.conclusion}")
    lines.append("")
    if top_rows:
        lines.append("## Top bag（按样本量）")
        lines.append("")
        lines.append("|bag_name|样本数|不一致数|差异率|")
        lines.append("|---|---:|---:|---:|")
        for bag, n, k, r in top_rows:
            lines.append(f"|{bag}|{n}|{k}|{r:.2%}|")
        lines.append("")
    lines.append("## 输出文件")
    lines.append(f"- overall_trend.png：累计/滚动/分箱三种视角的趋势图")
    if top_rows:
        lines.append(f"- bag_mismatch_top.png：样本量最大的Top{len(top_rows)}个bag差异率")

    exact_tr: Optional[TrendResult] = None
    exact_png: Optional[Path] = None
    exact_acc_png: Optional[Path] = None
    exact_report_ready = bool(acc_x_vals)
    if exact_report_ready:
        ax_arr = np.array(acc_x_vals, dtype=float)
        fp16_arr = np.array(fp16_ok_vals, dtype=int)
        fp8_arr = np.array(fp8_ok_vals, dtype=int)
        acc_order = np.argsort(ax_arr, kind="mergesort")
        ax_arr = ax_arr[acc_order]
        fp16_arr = fp16_arr[acc_order]
        fp8_arr = fp8_arr[acc_order]

        diff_arr = (fp16_arr != fp8_arr).astype(int)
        cum_diff = np.cumsum(diff_arr) / np.arange(1, diff_arr.size + 1)
        roll_dx, roll_diff = _moving_average_binary(diff_arr, window=int(args.window))
        diff_bin_stats = compute_bin_stats(ax_arr, diff_arr, bins=int(args.bins))
        exact_tr = analyze_trend(ax_arr, diff_arr, bins=int(args.bins))

        exact_png = out_dir / "exact_value_diff_trend.png"
        plot_three_panel_trend(
            out_png=exact_png,
            window=int(args.window),
            bins=int(args.bins),
            cum_rate=cum_diff,
            roll_x=roll_dx,
            roll_rate=roll_diff,
            bin_stats=diff_bin_stats,
            title_prefix="精确值(H/I列)差异",
        )

        exact_acc_png = out_dir / "exact_value_accuracy_compare.png"
        plot_accuracy_compare(
            out_png=exact_acc_png,
            window=int(args.window),
            bins=int(args.bins),
            fp16=fp16_arr,
            fp8=fp8_arr,
            x=ax_arr,
            title_prefix="精确值(H/I列)",
        )

        fp16_correct = int(fp16_arr.sum())
        fp8_correct = int(fp8_arr.sum())
        both_correct = int(((fp16_arr == 1) & (fp8_arr == 1)).sum())
        both_wrong = int(((fp16_arr == 0) & (fp8_arr == 0)).sum())
        fp16_only = int(((fp16_arr == 1) & (fp8_arr == 0)).sum())
        fp8_only = int(((fp16_arr == 0) & (fp8_arr == 1)).sum())
        acc_gap = (fp8_correct - fp16_correct) / diff_arr.size

        lines.append("")
        lines.append("# FP16精确值 vs FP8精确值 对比（H/I列）")
        lines.append("")
        lines.append(f"- fp16精确值列：{args.fp16_exact_col}（解析到第{fp16_exact_col_idx}列，表头={headers[fp16_exact_col_idx-1]!r}）")
        lines.append(f"- fp8精确值列：{args.fp8_exact_col}（解析到第{fp8_exact_col_idx}列，表头={headers[fp8_exact_col_idx-1]!r}）")
        lines.append("")
        lines.append("## 基本统计（仅统计H/I两列都有值的样本）")
        lines.append(f"- 可用样本数：{int(diff_arr.size)}")
        lines.append(f"- 覆盖率（可用/总一致性样本）：{(diff_arr.size / tr.n_valid):.4%}")
        lines.append(f"- fp16精确率：{(fp16_correct / diff_arr.size):.4%}")
        lines.append(f"- fp8精确率：{(fp8_correct / diff_arr.size):.4%}")
        lines.append(f"- 精确率差（fp8 - fp16）：{acc_gap:+.4%}")
        lines.append(f"- 精确值差异率（fp16与fp8一正一负）：{(diff_arr.mean()):.4%}")
        lines.append("")
        lines.append("## 四象限分解")
        lines.append(f"- 两者都精确：{both_correct} ({both_correct / diff_arr.size:.4%})")
        lines.append(f"- 两者都不精确：{both_wrong} ({both_wrong / diff_arr.size:.4%})")
        lines.append(f"- 仅fp16精确（fp8退化）：{fp16_only} ({fp16_only / diff_arr.size:.4%})")
        lines.append(f"- 仅fp8精确（fp8改善）：{fp8_only} ({fp8_only / diff_arr.size:.4%})")
        lines.append("")
        lines.append("## 趋势指标（差异率随数据量变化）")
        lines.append(f"- {exact_tr.conclusion}")
        if exact_tr.spearman_rho is not None and exact_tr.spearman_p is not None:
            lines.append(f"- Spearman相关：rho={exact_tr.spearman_rho:+.4f}, p={exact_tr.spearman_p:.3g}")
        if exact_tr.slope_per_10k is not None:
            lines.append(f"- 分箱线性斜率（每增加1万样本的差异率变化）：{exact_tr.slope_per_10k:+.4%}")
        if exact_tr.min_bin_rate is not None and exact_tr.max_bin_rate is not None:
            lines.append(f"- 分箱波动范围：{exact_tr.min_bin_rate:.2%} ~ {exact_tr.max_bin_rate:.2%}")
        lines.append("")
        lines.append("## 输出文件")
        lines.append("- exact_value_accuracy_compare.png：fp16精确率与fp8精确率同图对比（累计/滚动/分箱）")
        lines.append("- exact_value_diff_trend.png：精确值差异率（fp16与fp8一正一负）的累计/滚动/分箱趋势图")
    with report_md.open("w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(f"valid_samples={tr.n_valid} mismatch={tr.n_mismatch} rate={tr.mismatch_rate:.4%}")
    print(f"conclusion={tr.conclusion}")
    print(f"out_dir={out_dir}")
    if exact_report_ready and exact_tr is not None:
        print(f"exact_value_samples={exact_tr.n_valid} exact_value_diff_rate={exact_tr.mismatch_rate:.4%}")
    print(f"overall_plot={overall_png}")
    print(f"report={report_md}")
    if exact_png is not None:
        print(f"exact_value_plot={exact_png}")
    if exact_acc_png is not None:
        print(f"exact_value_accuracy_plot={exact_acc_png}")



if __name__ == "__main__":
    main()
