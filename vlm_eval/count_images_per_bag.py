# -*- coding: utf-8 -*-
import argparse
import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


RUN_ROOT = r""
RUN_IMAGES_DIRNAME = "Images_resize"
RUN_EXTS = [".png"]
RUN_WRITE_XLSX = True


_F_SUFFIX_RE = re.compile(r"_f\d+$")


@dataclass
class Row:
    bag: str
    kind: str
    camera_dir: str
    total: int
    unique: int
    collision: int
    dir_path: str


def _parse_base_timestamp(filename: str) -> Optional[str]:
    name = filename
    lower = name.lower()
    for ext in (".png", ".jpg", ".jpeg"):
        if lower.endswith(ext):
            name = name[: -len(ext)]
            break
    name = _F_SUFFIX_RE.sub("", name)
    if "." not in name:
        return None
    left, right = name.split(".", 1)
    if not (left.isdigit() and right.isdigit()):
        return None
    return name


def _count_images(dir_path: Path, exts: Tuple[str, ...]) -> Tuple[int, int, int]:
    if not dir_path.exists() or not dir_path.is_dir():
        return 0, 0, 0
    total = 0
    uniq = set()
    for p in dir_path.iterdir():
        if not p.is_file():
            continue
        if p.suffix.lower() not in exts:
            continue
        total += 1
        ts = _parse_base_timestamp(p.name)
        if ts:
            uniq.add(ts)
    unique = len(uniq)
    collision = total - unique if total >= unique else 0
    return total, unique, collision


def _resolve_images_root(bag_dir: Path, images_dirname: str) -> Optional[Path]:
    if not bag_dir.exists() or not bag_dir.is_dir():
        return None
    if bag_dir.name == images_dirname:
        return bag_dir
    p = bag_dir / images_dirname
    if p.is_dir():
        return p
    return None


def _write_csv(path: Path, rows: List[Dict[str, str]]) -> None:
    if not rows:
        return
    cols = list(rows[0].keys())
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _try_write_xlsx(path: Path, rows: List[Dict[str, str]]) -> bool:
    try:
        from openpyxl import Workbook
    except Exception:
        return False

    wb = Workbook()
    ws = wb.active
    ws.title = "report"
    if rows:
        header = list(rows[0].keys())
        ws.append(header)
        for r in rows:
            ws.append([r.get(k, "") for k in header])
        ws.freeze_panes = "A2"
    wb.save(path)
    return True


def main():
    parser = argparse.ArgumentParser(description="统计每个bag每个相机目录的图片数量")
    parser.add_argument("--root", default=RUN_ROOT, help="导出根目录（含多个bag子目录）或 Images_resize 目录")
    parser.add_argument("--images-dirname", default=RUN_IMAGES_DIRNAME, help="图片根目录名（默认 Images_resize）")
    parser.add_argument("--ext", action="append", default=None, help="图片扩展名（如 .png，可重复，默认取脚本内 RUN_EXTS）")
    parser.add_argument("--out", default=None, help="输出目录（默认写到 root 下）")
    parser.add_argument("--no-xlsx", action="store_true", help="不输出xlsx")
    args = parser.parse_args()

    if not args.root:
        raise RuntimeError("root is empty (set RUN_ROOT or pass --root)")
    root = Path(args.root)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(str(root))

    exts_list = args.ext if args.ext else list(RUN_EXTS)
    exts = tuple([e.lower() if e.startswith(".") else ("." + e.lower()) for e in exts_list])

    out_dir = Path(args.out) if args.out else root
    out_dir.mkdir(parents=True, exist_ok=True)

    bag_dirs: List[Path] = []
    if root.name == args.images_dirname:
        bag_dirs = [root.parent]
    else:
        for p in root.iterdir():
            if not p.is_dir():
                continue
            if _resolve_images_root(p, args.images_dirname) is not None:
                bag_dirs.append(p)
        bag_dirs.sort(key=lambda x: x.name)

    report_rows: List[Dict[str, str]] = []
    summary_rows: List[Dict[str, str]] = []

    for bag_dir in bag_dirs:
        images_root = _resolve_images_root(bag_dir, args.images_dirname)
        if images_root is None:
            continue
        camera_dirs = sorted([d for d in images_root.iterdir() if d.is_dir()], key=lambda x: x.name)
        bag_total = 0
        bag_unique = 0
        bag_collision = 0

        for cam_dir in camera_dirs:
            total, unique, collision = _count_images(cam_dir, exts=exts)
            bag_total += total
            bag_unique += unique
            bag_collision += collision
            report_rows.append(
                {
                    "bag": bag_dir.name,
                    "camera_dir": cam_dir.name,
                    "total": str(total),
                    "unique": str(unique),
                    "collision": str(collision),
                    "dir": str(cam_dir),
                }
            )

        summary_rows.append(
            {
                "bag": bag_dir.name,
                "camera_dirs": str(len(camera_dirs)),
                "total": str(bag_total),
                "unique": str(bag_unique),
                "collision": str(bag_collision),
                "images_root": str(images_root),
            }
        )

    report_csv = out_dir / "image_count_report.csv"
    summary_csv = out_dir / "image_count_summary.csv"
    _write_csv(report_csv, report_rows)
    _write_csv(summary_csv, summary_rows)

    write_xlsx = RUN_WRITE_XLSX and (not args.no_xlsx)
    if write_xlsx:
        _try_write_xlsx(out_dir / "image_count_report.xlsx", report_rows)
        _try_write_xlsx(out_dir / "image_count_summary.xlsx", summary_rows)

    print(f"bags: {len(bag_dirs)}")
    print(f"report: {report_csv}")
    print(f"summary: {summary_csv}")


if __name__ == "__main__":
    main()
