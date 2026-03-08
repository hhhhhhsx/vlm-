import argparse
import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


DEFAULT_ROOT = r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\bags_png_fixed"
DEFAULT_IMAGES_DIRNAME = "Images_resize"
DEFAULT_EXPECTED_WIDE = 300
DEFAULT_EXPECTED_FAR = 300
DEFAULT_FPS = 10


@dataclass
class BagRow:
    bag_name: str
    bag_dir: str
    camera_forward_wide: int
    camera_forward_far: int
    total: int
    first_wide: str
    last_wide: str
    first_far: str
    last_far: str


def _base_png_name(name: str) -> str:
    if not name.lower().endswith(".png"):
        return name
    if "_f" not in name:
        return name
    left = name.split("_f", 1)[0]
    return f"{left}.png"


def _count_pngs(dir_path: Path) -> Tuple[int, int, int, Optional[str], Optional[str]]:
    if not dir_path.exists() or not dir_path.is_dir():
        return 0, 0, 0, None, None
    files = sorted([p.name for p in dir_path.glob("*.png")])
    if not files:
        return 0, 0, 0, None, None

    base_names = [_base_png_name(n) for n in files]
    base_sorted = sorted(set(base_names))
    unique = len(base_sorted)
    dup_files = len(files) - unique
    first = base_sorted[0] if base_sorted else None
    last = base_sorted[-1] if base_sorted else None
    return len(files), unique, dup_files, first, last


def _ok_text(actual: int, expected: int) -> str:
    if expected <= 0:
        return "NA"
    if actual == expected:
        return "OK"
    if actual < expected:
        return "MISS"
    return "EXTRA"


def _ok_text_cn(actual: int, expected: int) -> str:
    if expected <= 0:
        return "NA"
    if actual == expected:
        return "正常"
    if actual < expected:
        return "缺帧"
    return "多帧"


def _parse_duration_sec_from_bag_name(bag_name: str) -> Optional[int]:
    tokens = bag_name.split("_")
    candidates: List[int] = []
    for t in tokens:
        if t.isdigit():
            v = int(t)
            if 1 <= v <= 300:
                candidates.append(v)
    if not candidates:
        m = re.search(r"_([0-9]{1,3})_", bag_name)
        if not m:
            return None
        candidates.append(int(m.group(1)))

    preferred = [v for v in candidates if v in {5, 10, 15, 20, 30, 60}]
    if preferred:
        return max(preferred)
    return max(candidates)


def _try_write_xlsx(out_path: Path, rows: List[Dict[str, object]]) -> bool:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except Exception:
        return False
    wb = Workbook()
    ws = wb.active
    ws.title = "image_list"
    if rows:
        header = list(rows[0].keys())
        ws.append(header)
        for r in rows:
            ws.append([r.get(k, "") for k in header])
        ws.freeze_panes = "A2"

        header_font = Font(bold=True)
        header_fill = PatternFill("solid", fgColor="E5E7EB")
        center = Alignment(horizontal="center", vertical="center")
        for c in range(1, len(header) + 1):
            cell = ws.cell(row=1, column=c)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = center

        ok_fill = PatternFill("solid", fgColor="DCFCE7")
        miss_fill = PatternFill("solid", fgColor="FEE2E2")
        extra_fill = PatternFill("solid", fgColor="FEF3C7")
        na_fill = PatternFill("solid", fgColor="F3F4F6")
        for r in range(2, len(rows) + 2):
            for ok_col in ["wide_ok", "far_ok", "total_ok", "wide结论", "far结论", "总体结论"]:
                if ok_col not in header:
                    continue
                c = header.index(ok_col) + 1
                cell = ws.cell(row=r, column=c)
                v = str(cell.value or "")
                cell.alignment = center
                if v in {"OK", "正常"}:
                    cell.fill = ok_fill
                elif v in {"MISS", "缺帧"}:
                    cell.fill = miss_fill
                elif v in {"EXTRA", "多帧"}:
                    cell.fill = extra_fill
                else:
                    cell.fill = na_fill

            for delta_col in ["wide_delta", "far_delta", "total_delta", "wide差值", "far差值", "总差值"]:
                if delta_col not in header:
                    continue
                c = header.index(delta_col) + 1
                cell = ws.cell(row=r, column=c)
                cell.alignment = center
                try:
                    dv = int(cell.value)
                except Exception:
                    continue
                if dv == 0:
                    cell.fill = ok_fill
                elif dv < 0:
                    cell.fill = miss_fill
                else:
                    cell.fill = extra_fill

        for idx, name in enumerate(header, start=1):
            width = 12
            if name in {"bag_name", "bag_dir", "bag名", "bag目录"}:
                width = 60
            elif name.endswith("_first") or name.endswith("_last"):
                width = 26
            elif name.endswith("_ok"):
                width = 10
            elif name.endswith("起始") or name.endswith("结束"):
                width = 22
            elif name.endswith("结论"):
                width = 10
            ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width
    wb.save(out_path)
    return True


def _build_rows_detail(args, bag_dirs: List[Path]) -> List[Dict[str, object]]:
    out_rows: List[Dict[str, object]] = []
    for bag_dir in bag_dirs:
        images_root = bag_dir / args.images_dirname
        wide_dir = images_root / args.wide_dir
        far_dir = images_root / args.far_dir

        wide_files, wide_unique, wide_dup_files, wide_first, wide_last = _count_pngs(wide_dir)
        far_files, far_unique, far_dup_files, far_first, far_last = _count_pngs(far_dir)

        wide_n = wide_unique if args.count_mode == "unique" else wide_files
        far_n = far_unique if args.count_mode == "unique" else far_files
        total = wide_n + far_n

        wide_expected = int(args.expected_wide)
        far_expected = int(args.expected_far)
        if args.auto_expected:
            sec = _parse_duration_sec_from_bag_name(bag_dir.name)
            if sec is not None and int(args.fps) > 0:
                wide_expected = int(sec) * int(args.fps)
                far_expected = int(sec) * int(args.fps)
        total_expected = (wide_expected if wide_expected > 0 else 0) + (far_expected if far_expected > 0 else 0)
        wide_delta = wide_n - wide_expected if wide_expected > 0 else ""
        far_delta = far_n - far_expected if far_expected > 0 else ""
        total_delta = total - total_expected if total_expected > 0 else ""

        out_rows.append(
            {
                "bag_name": bag_dir.name,
                "bag_dir": str(bag_dir),
                "camera_forward_wide_pngs": wide_n,
                "wide_files": wide_files,
                "wide_unique": wide_unique,
                "wide_dup_files": wide_dup_files,
                "wide_expected": wide_expected,
                "wide_delta": wide_delta,
                "wide_ok": _ok_text(wide_n, wide_expected),
                "camera_forward_far_pngs": far_n,
                "far_files": far_files,
                "far_unique": far_unique,
                "far_dup_files": far_dup_files,
                "far_expected": far_expected,
                "far_delta": far_delta,
                "far_ok": _ok_text(far_n, far_expected),
                "total_pngs": total,
                "total_expected": total_expected,
                "total_delta": total_delta,
                "total_ok": _ok_text(total, total_expected),
                "wide_first": wide_first or "",
                "wide_last": wide_last or "",
                "far_first": far_first or "",
                "far_last": far_last or "",
            }
        )
    return out_rows


def _build_rows_simple(args, bag_dirs: List[Path]) -> List[Dict[str, object]]:
    out_rows: List[Dict[str, object]] = []
    for bag_dir in bag_dirs:
        images_root = bag_dir / args.images_dirname
        wide_dir = images_root / args.wide_dir
        far_dir = images_root / args.far_dir

        wide_files, wide_unique, wide_dup_files, wide_first, wide_last = _count_pngs(wide_dir)
        far_files, far_unique, far_dup_files, far_first, far_last = _count_pngs(far_dir)

        wide_n = wide_unique if args.count_mode == "unique" else wide_files
        far_n = far_unique if args.count_mode == "unique" else far_files
        total = wide_n + far_n

        sec = _parse_duration_sec_from_bag_name(bag_dir.name) if args.auto_expected else None
        wide_expected = int(args.expected_wide)
        far_expected = int(args.expected_far)
        if sec is not None and int(args.fps) > 0:
            wide_expected = int(sec) * int(args.fps)
            far_expected = int(sec) * int(args.fps)
        total_expected = (wide_expected if wide_expected > 0 else 0) + (far_expected if far_expected > 0 else 0)

        wide_delta = wide_n - wide_expected if wide_expected > 0 else ""
        far_delta = far_n - far_expected if far_expected > 0 else ""
        total_delta = total - total_expected if total_expected > 0 else ""

        out_rows.append(
            {
                "bag名": bag_dir.name,
                "bag目录": str(bag_dir),
                "时长(秒)": int(sec) if sec is not None else "",
                "wide帧数": wide_n,
                "far帧数": far_n,
                "总帧数": total,
                "wide重复文件数": wide_dup_files,
                "far重复文件数": far_dup_files,
                "期望wide": wide_expected,
                "期望far": far_expected,
                "wide差值": wide_delta,
                "far差值": far_delta,
                "总差值": total_delta,
                "wide结论": _ok_text_cn(wide_n, wide_expected),
                "far结论": _ok_text_cn(far_n, far_expected),
                "总体结论": _ok_text_cn(total, total_expected),
                "wide起始": wide_first or "",
                "wide结束": wide_last or "",
                "far起始": far_first or "",
                "far结束": far_last or "",
            }
        )
    return out_rows


def main():
    parser = argparse.ArgumentParser(description="统计每个bag解包出来的图片数量，并导出表格")
    parser.add_argument("--root", default=DEFAULT_ROOT, help="解包输出根目录（含多个bag子目录）")
    parser.add_argument("--images-dirname", default=DEFAULT_IMAGES_DIRNAME, help="图片根目录名（默认 Images_resize）")
    parser.add_argument("--wide-dir", default="camera_forward_wide", help="wide相机子目录名")
    parser.add_argument("--far-dir", default="camera_forward_far", help="far相机子目录名")
    parser.add_argument("--expected-wide", type=int, default=DEFAULT_EXPECTED_WIDE, help="wide期望帧数（默认300）")
    parser.add_argument("--expected-far", type=int, default=DEFAULT_EXPECTED_FAR, help="far期望帧数（默认300）")
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS, help="帧率（用于按bag时长推断期望帧数，默认10）")
    parser.add_argument(
        "--auto-expected",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="根据bag_name中的时长（如 _5_/_15_/_30_）自动推断期望帧数",
    )
    parser.add_argument(
        "--count-mode",
        choices=["unique", "files"],
        default="unique",
        help="统计口径：unique=按去重后的时间戳计数；files=按实际png文件数计数",
    )
    parser.add_argument(
        "--format",
        choices=["simple", "detail"],
        default="simple",
        help="输出格式：simple=简版中文表头 / detail=详细英文表头",
    )
    parser.add_argument("--out", default=None, help="输出文件前缀（默认写到 root 同级）")
    args = parser.parse_args()

    root = Path(args.root)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(str(root))

    out_prefix = Path(args.out) if args.out else (root.parent / "extracted_image_list")
    out_prefix.parent.mkdir(parents=True, exist_ok=True)

    bag_dirs = sorted([p for p in root.iterdir() if p.is_dir()], key=lambda p: p.name)
    out_rows = _build_rows_simple(args, bag_dirs) if args.format == "simple" else _build_rows_detail(args, bag_dirs)

    csv_path = out_prefix.with_suffix(".csv")
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        if out_rows:
            w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
            w.writeheader()
            for r in out_rows:
                w.writerow(r)

    xlsx_path = out_prefix.with_suffix(".xlsx")
    wrote_xlsx = _try_write_xlsx(xlsx_path, out_rows)

    print(f"bags={len(out_rows)}")
    print(f"csv={csv_path}")
    if wrote_xlsx:
        print(f"xlsx={xlsx_path}")
    else:
        print("xlsx=SKIP (openpyxl not available)")


if __name__ == "__main__":
    main()
