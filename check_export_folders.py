# -*- coding: utf-8 -*-
import csv
import os
import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


ROOT_EXPORT_DIR = r"/mnt/sda/oss_data/local_png_datashare_l4_im_prod/20260128"
IMAGES_SUBDIR = "Images_resize"
CAMERA_SUBDIRS = [
    "camera_forward_wide",
    "camera_forward_far",
]
EXPECTED_PER_CAMERA = 300

WRITE_CSV = True
WRITE_XLSX = True


@dataclass
class BagReport:
    bag_name: str
    bag_dir: str
    images_dir: str
    status: str
    counts: Dict[str, int]
    unique_counts: Dict[str, int]
    collision_counts: Dict[str, int]
    missing_dirs: List[str]
    note: str


def _count_pngs(p: Path) -> int:
    if not p.exists() or not p.is_dir():
        return 0
    return sum(1 for x in p.iterdir() if x.is_file() and x.suffix.lower() == ".png")

def _parse_timestamp_from_png_name(name: str) -> Optional[str]:
    if not name.lower().endswith(".png"):
        return None
    stem = name[:-4]
    if "_f" in stem:
        left, right = stem.rsplit("_f", 1)
        if right.isdigit():
            return left
    return stem


def _count_unique_and_collisions(p: Path) -> Tuple[int, int]:
    if not p.exists() or not p.is_dir():
        return 0, 0
    ts_set = set()
    total = 0
    for x in p.iterdir():
        if not x.is_file() or x.suffix.lower() != ".png":
            continue
        total += 1
        ts = _parse_timestamp_from_png_name(x.name)
        if ts:
            ts_set.add(ts)
    unique = len(ts_set)
    collisions = total - unique if total >= unique else 0
    return unique, collisions


def _analyze_bag_folder(bag_dir: Path, expected: int) -> BagReport:
    bag_name = bag_dir.name
    images_dir = bag_dir / IMAGES_SUBDIR
    counts: Dict[str, int] = {}
    unique_counts: Dict[str, int] = {}
    collision_counts: Dict[str, int] = {}
    missing_dirs: List[str] = []

    if not images_dir.exists():
        return BagReport(
            bag_name=bag_name,
            bag_dir=str(bag_dir),
            images_dir=str(images_dir),
            status="missing_images_dir",
            counts={},
            unique_counts={},
            collision_counts={},
            missing_dirs=[str(images_dir)],
            note="",
        )

    for sub in CAMERA_SUBDIRS:
        cam_dir = images_dir / sub
        if not cam_dir.exists():
            missing_dirs.append(str(cam_dir))
            counts[sub] = 0
            unique_counts[sub] = 0
            collision_counts[sub] = 0
        else:
            counts[sub] = _count_pngs(cam_dir)
            u, c = _count_unique_and_collisions(cam_dir)
            unique_counts[sub] = u
            collision_counts[sub] = c

    bad = False
    note_parts: List[str] = []
    for sub in CAMERA_SUBDIRS:
        if unique_counts.get(sub, 0) != int(expected):
            bad = True
            note_parts.append(f"{sub}:unique!=expected")
        if collision_counts.get(sub, 0) > 0:
            bad = True
            note_parts.append(f"{sub}:collision")
        if counts.get(sub, 0) != int(expected):
            bad = True
            note_parts.append(f"{sub}:total!=expected")

    status = "ok" if (not missing_dirs and not bad) else "bad"
    if missing_dirs:
        note_parts.insert(0, "missing_camera_dir")
    note = " | ".join(note_parts)

    return BagReport(
        bag_name=bag_name,
        bag_dir=str(bag_dir),
        images_dir=str(images_dir),
        status=status,
        counts=counts,
        unique_counts=unique_counts,
        collision_counts=collision_counts,
        missing_dirs=missing_dirs,
        note=note,
    )


def _write_csv(out_path: Path, reports: List[BagReport]) -> None:
    columns = ["bag_name", "status", "note", "bag_dir", "images_dir"]
    for sub in CAMERA_SUBDIRS:
        columns.append(f"{sub}_count")
        columns.append(f"{sub}_unique")
        columns.append(f"{sub}_collision")
    columns.append("missing_dirs")

    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in reports:
            row = {
                "bag_name": r.bag_name,
                "status": r.status,
                "note": r.note,
                "bag_dir": r.bag_dir,
                "images_dir": r.images_dir,
                "missing_dirs": " | ".join(r.missing_dirs),
            }
            for sub in CAMERA_SUBDIRS:
                row[f"{sub}_count"] = r.counts.get(sub, 0)
                row[f"{sub}_unique"] = r.unique_counts.get(sub, 0)
                row[f"{sub}_collision"] = r.collision_counts.get(sub, 0)
            w.writerow(row)


def _try_write_xlsx(out_path: Path, reports: List[BagReport]) -> bool:
    try:
        from openpyxl import Workbook
    except Exception:
        return False

    wb = Workbook()
    ws = wb.active
    ws.title = "report"
    header = ["bag_name", "status", "note"]
    for sub in CAMERA_SUBDIRS:
        header.append(f"{sub}_count")
        header.append(f"{sub}_unique")
        header.append(f"{sub}_collision")
    header.extend(["bag_dir", "images_dir", "missing_dirs"])
    ws.append(header)

    for r in reports:
        row = [r.bag_name, r.status, r.note]
        for sub in CAMERA_SUBDIRS:
            row.append(r.counts.get(sub, 0))
            row.append(r.unique_counts.get(sub, 0))
            row.append(r.collision_counts.get(sub, 0))
        row.extend([r.bag_dir, r.images_dir, " | ".join(r.missing_dirs)])
        ws.append(row)

    ws.freeze_panes = "A2"
    wb.save(out_path)
    return True


def _write_bad_list(out_path: Path, reports: List[BagReport]) -> None:
    bad = [r for r in reports if r.status != "ok"]
    out_path.write_text("\n".join([r.bag_name for r in bad]), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="统计导出目录下每个bag的图片数量并筛选异常")
    parser.add_argument("--root", default=ROOT_EXPORT_DIR, help="导出根目录（下面应是多个bag同名文件夹）")
    parser.add_argument("--expected", type=int, default=EXPECTED_PER_CAMERA, help="每个相机期望PNG数量")
    parser.add_argument("--no-xlsx", action="store_true", help="不输出xlsx")
    parser.add_argument("--no-csv", action="store_true", help="不输出csv")
    args = parser.parse_args()

    root = Path(args.root).expanduser()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"ROOT_EXPORT_DIR not found: {root}")
    expected = int(args.expected)
    write_xlsx = (not args.no_xlsx)
    write_csv = (not args.no_csv)

    bag_dirs = sorted([p for p in root.iterdir() if p.is_dir()], key=lambda x: x.name)
    reports = [_analyze_bag_folder(p, expected=expected) for p in bag_dirs]

    ok_n = sum(1 for r in reports if r.status == "ok")
    bad_n = len(reports) - ok_n

    out_csv = root / "export_check_report.csv"
    out_xlsx = root / "export_check_report.xlsx"
    out_bad = root / "export_check_bad_bags.txt"

    if write_csv:
        _write_csv(out_csv, reports)
    wrote_xlsx = False
    if write_xlsx:
        wrote_xlsx = _try_write_xlsx(out_xlsx, reports)
    _write_bad_list(out_bad, reports)

    print(f"root: {root}")
    print(f"bags: {len(reports)} | ok: {ok_n} | bad: {bad_n}")
    if write_csv:
        print(f"csv: {out_csv}")
    if write_xlsx:
        if wrote_xlsx:
            print(f"xlsx: {out_xlsx}")
        else:
            print("xlsx: skipped (openpyxl not installed)")
    print(f"bad_list: {out_bad}")


if __name__ == "__main__":
    main()
