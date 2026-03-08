# -*- coding: utf-8 -*-
import argparse
import csv
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


DEFAULT_INTERVAL_SEC = 1.0
DEFAULT_FPS = 10.0
DEFAULT_EXPECTED_FRAMES = 300

RUN_ROOT = r"D:\0202_images"
RUN_OUT = r"D:\0202_images_cz"
RUN_INTERVAL_SEC = DEFAULT_INTERVAL_SEC
RUN_FPS = DEFAULT_FPS
RUN_EXPECTED_FRAMES = DEFAULT_EXPECTED_FRAMES
RUN_EXT = "png"
RUN_CAMERAS = []
RUN_BATCH = True
RUN_WRITE_GLOBAL_LIST = True
RUN_OUT_IMAGES_DIRNAME = "Images_resize"


_F_SUFFIX_RE = re.compile(r"_f\d+$")


@dataclass
class ImageItem:
    path: Path
    timestamp_str: str
    timestamp_sec: float


def _parse_timestamp_from_name(name: str) -> Optional[str]:
    if name.lower().endswith(".png"):
        stem = name[:-4]
    elif name.lower().endswith(".jpg"):
        stem = name[:-4]
    elif name.lower().endswith(".jpeg"):
        stem = name[:-5]
    else:
        return None

    stem2 = _F_SUFFIX_RE.sub("", stem)
    if "." not in stem2:
        return None
    left, right = stem2.split(".", 1)
    if not (left.isdigit() and right.isdigit()):
        return None
    return stem2


def _ts_str_to_float(ts: str) -> float:
    try:
        sec_str, micro_str = ts.split(".", 1)
        sec = int(sec_str)
        micro = int(micro_str)
        return float(sec) + float(micro) / 1e6
    except Exception:
        try:
            return float(ts)
        except Exception:
            return 0.0


def _collect_images(dir_path: Path, exts: Tuple[str, ...]) -> List[ImageItem]:
    items: List[ImageItem] = []
    if not dir_path.exists() or not dir_path.is_dir():
        return items
    for p in dir_path.iterdir():
        if not p.is_file():
            continue
        if p.suffix.lower() not in exts:
            continue
        ts = _parse_timestamp_from_name(p.name)
        if not ts:
            continue
        items.append(ImageItem(path=p, timestamp_str=ts, timestamp_sec=_ts_str_to_float(ts)))
    items.sort(key=lambda x: (x.timestamp_sec, x.path.name))
    return items


def _dedup_by_timestamp(items: List[ImageItem]) -> List[ImageItem]:
    out: List[ImageItem] = []
    seen = set()
    for it in items:
        if it.timestamp_str in seen:
            continue
        seen.add(it.timestamp_str)
        out.append(it)
    return out


def _select_every_interval(items: List[ImageItem], interval_sec: float, fps: float, expected_frames: int) -> List[ImageItem]:
    if not items:
        return []

    if fps > 0 and expected_frames > 0:
        duration = float(expected_frames) / float(fps)
        max_t = items[0].timestamp_sec + duration - 1e-9
    else:
        max_t = items[-1].timestamp_sec

    t0 = items[0].timestamp_sec
    targets: List[float] = []
    k = 0
    while True:
        t = t0 + float(k) * float(interval_sec)
        if t > max_t:
            break
        targets.append(t)
        k += 1

    selected: List[ImageItem] = []
    idx = 0
    n = len(items)
    for t in targets:
        while idx + 1 < n and items[idx].timestamp_sec < t:
            idx += 1
        best = items[idx]
        if idx > 0:
            prev = items[idx - 1]
            if abs(prev.timestamp_sec - t) <= abs(best.timestamp_sec - t):
                best = prev
        if selected and selected[-1].timestamp_str == best.timestamp_str:
            continue
        selected.append(best)
    return selected


def _resolve_bag_dir(root: Path) -> Tuple[Path, Dict[str, Path]]:
    p = root
    if p.is_file():
        raise ValueError("root must be a directory")
    if (p / "Images_resize").is_dir():
        images_root = p / "Images_resize"
    elif p.name == "Images_resize":
        images_root = p
    else:
        raise ValueError("root must be a bag folder or Images_resize folder")
    cameras = {d.name: d for d in images_root.iterdir() if d.is_dir()}
    return images_root, cameras


def _ensure_dir(p: Path):
    p.mkdir(parents=True, exist_ok=True)

def _try_resolve_images_root(p: Path) -> Optional[Path]:
    if not p.exists() or not p.is_dir():
        return None
    if (p / "Images_resize").is_dir():
        return p / "Images_resize"
    if p.name == "Images_resize":
        return p
    return None

def _iter_bag_dirs(root: Path) -> List[Path]:
    bag_dirs: List[Path] = []
    for p in root.iterdir():
        if not p.is_dir():
            continue
        if (p / "Images_resize").is_dir():
            bag_dirs.append(p)
    bag_dirs.sort(key=lambda x: x.name)
    return bag_dirs


def _copy_selected(selected: List[ImageItem], out_dir: Path) -> int:
    _ensure_dir(out_dir)
    copied = 0
    for it in selected:
        dst = out_dir / it.path.name
        shutil.copy2(it.path, dst)
        copied += 1
    return copied


def _write_csv(out_path: Path, rows: List[Dict[str, str]]):
    if not rows:
        return
    cols = list(rows[0].keys())
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def main():
    parser = argparse.ArgumentParser(description="按时间戳每N秒抽取一张图并复制到新目录")
    parser.add_argument("--root", default=RUN_ROOT, help="bag导出目录（bag名目录）或 Images_resize 目录")
    parser.add_argument("--out", default=RUN_OUT, help="输出目录（默认 root/Images_resize_sampled）")
    parser.add_argument("--interval-sec", type=float, default=RUN_INTERVAL_SEC, help="采样间隔秒数，默认5")
    parser.add_argument("--fps", type=float, default=RUN_FPS, help="用于估算时长的fps，默认10")
    parser.add_argument("--expected-frames", type=int, default=RUN_EXPECTED_FRAMES, help="用于估算时长的总帧数，默认300")
    parser.add_argument("--ext", default=RUN_EXT, choices=["png", "jpg", "jpeg"], help="输入图片扩展名")
    parser.add_argument("--camera", action="append", default=None, help="只处理某个相机子目录名，可重复传参")
    args = parser.parse_args()

    if not args.root:
        raise RuntimeError("root is empty (set RUN_ROOT or pass --root)")
    root = Path(args.root)
    exts = (("." + args.ext).lower(),)
    bag_dirs: List[Path] = []
    images_root = _try_resolve_images_root(root)
    if images_root is not None:
        bag_dirs = [images_root.parent] if images_root.name == "Images_resize" else [root]
    elif RUN_BATCH and root.exists() and root.is_dir():
        bag_dirs = _iter_bag_dirs(root)
    else:
        images_root2, _ = _resolve_bag_dir(root)
        bag_dirs = [images_root2.parent]

    global_rows: List[Dict[str, str]] = []
    total_copied_all = 0

    for bag_dir in bag_dirs:
        images_root, cameras = _resolve_bag_dir(bag_dir)

        if args.out:
            out_root = Path(args.out) / bag_dir.name / RUN_OUT_IMAGES_DIRNAME
        elif RUN_OUT:
            out_root = Path(RUN_OUT) / bag_dir.name / RUN_OUT_IMAGES_DIRNAME
        else:
            out_root = images_root.parent / "Images_resize_sampled"

        if args.camera:
            selected_cameras = args.camera
        elif RUN_CAMERAS:
            selected_cameras = list(RUN_CAMERAS)
        else:
            selected_cameras = sorted(cameras.keys())
        selected_cameras = [c for c in selected_cameras if c in cameras]

        bag_rows: List[Dict[str, str]] = []
        bag_copied = 0
        for cam in selected_cameras:
            cam_dir = cameras[cam]
            items = _dedup_by_timestamp(_collect_images(cam_dir, exts=exts))
            selected = _select_every_interval(
                items,
                interval_sec=float(args.interval_sec),
                fps=float(args.fps),
                expected_frames=int(args.expected_frames),
            )
            out_dir = out_root / cam
            copied = _copy_selected(selected, out_dir)
            bag_copied += copied
            for it in selected:
                row = {
                    "bag": bag_dir.name,
                    "camera": cam,
                    "timestamp": it.timestamp_str,
                    "timestamp_sec": f"{it.timestamp_sec:.6f}",
                    "src": str(it.path),
                    "dst": str(out_dir / it.path.name),
                }
                bag_rows.append(row)
                global_rows.append(row)

        _ensure_dir(out_root)
        _write_csv(out_root / "sampled_list.csv", bag_rows)
        total_copied_all += bag_copied
        print(f"bag: {bag_dir.name} | cameras: {len(selected_cameras)} | copied: {bag_copied} | out: {out_root}")

    if RUN_WRITE_GLOBAL_LIST and len(bag_dirs) > 1:
        if args.out:
            global_root = Path(args.out)
        elif RUN_OUT:
            global_root = Path(RUN_OUT)
        else:
            global_root = root
        _ensure_dir(global_root)
        _write_csv(global_root / "sampled_list_all.csv", global_rows)
        print(f"global_list: {global_root / 'sampled_list_all.csv'}")
    print(f"bags: {len(bag_dirs)} | copied_total: {total_copied_all}")


if __name__ == "__main__":
    main()
