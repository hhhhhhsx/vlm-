# -*- coding: utf-8 -*-
import argparse
import os
from pathlib import Path

from openpyxl import Workbook


def _resolve_images_root(path_str: str) -> Path:
    p = Path(path_str).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"路径不存在: {p}")
    if p.is_dir() and p.name == "Images_resize":
        return p
    candidate = p / "Images_resize"
    if candidate.exists() and candidate.is_dir():
        return candidate
    return p


def _list_camera_dirs(images_root: Path):
    return sorted([d for d in images_root.iterdir() if d.is_dir()], key=lambda x: x.name)


def _list_png_files(camera_dir: Path):
    files = [p for p in camera_dir.iterdir() if p.is_file() and p.suffix.lower() == ".png"]
    files.sort(key=lambda x: x.name)
    return files


def _write_sheet(ws, rows):
    ws.append(["camera", "filename", "timestamp", "full_path"])
    for camera, filename, timestamp, full_path in rows:
        ws.append([camera, filename, timestamp, full_path])
    ws.freeze_panes = "A2"


def main():
    parser = argparse.ArgumentParser(description="导出图片文件名到Excel")
    parser.add_argument("--path", required=True, help="bag同名文件夹路径 或 Images_resize 路径")
    parser.add_argument("--output", default=None, help="输出xlsx路径（默认写到 Images_resize/image_list.xlsx）")
    parser.add_argument("--one-sheet", action="store_true", help="只生成一个总表sheet（默认会按相机分sheet）")
    args = parser.parse_args()

    images_root = _resolve_images_root(args.path)
    if args.output:
        out_path = Path(args.output).expanduser().resolve()
    else:
        out_path = images_root / "image_list.xlsx"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    camera_dirs = _list_camera_dirs(images_root)
    if not camera_dirs:
        raise RuntimeError(f"未找到相机子目录: {images_root}")

    all_rows = []
    per_camera_rows = {}
    for cam_dir in camera_dirs:
        cam_name = cam_dir.name
        rows = []
        for p in _list_png_files(cam_dir):
            filename = p.name
            timestamp = p.stem
            rows.append((cam_name, filename, timestamp, str(p)))
        per_camera_rows[cam_name] = rows
        all_rows.extend(rows)

    wb = Workbook()
    ws_all = wb.active
    ws_all.title = "all"
    _write_sheet(ws_all, all_rows)

    if not args.one_sheet:
        for cam_name, rows in per_camera_rows.items():
            ws = wb.create_sheet(title=cam_name[:31])
            _write_sheet(ws, rows)

    wb.save(out_path)
    print(f"已生成: {out_path}")
    print(f"总计: {len(all_rows)}")
    for cam_name, rows in per_camera_rows.items():
        print(f"{cam_name}: {len(rows)}")


if __name__ == "__main__":
    main()

