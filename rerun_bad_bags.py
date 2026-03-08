# -*- coding: utf-8 -*-
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _read_bag_names(p: Path):
    names = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        names.append(s)
    return names


def _safe_bag_name(name: str) -> bool:
    if name in {".", ".."}:
        return False
    if "/" in name or "\\" in name:
        return False
    return True


def _rm_tree(p: Path):
    if p.exists():
        shutil.rmtree(p)


def _run(cmd, cwd=None):
    subprocess.run(cmd, cwd=cwd, check=True)


def main():
    parser = argparse.ArgumentParser(description="只重跑 export_check_bad_bags.txt 里的 bag")
    parser.add_argument("--bag-dir", required=True, help="原始bag文件夹（里面是 *.bag）")
    parser.add_argument("--out-root", required=True, help="导出根目录（下面是bag同名文件夹）")
    parser.add_argument("--bad-list", default=None, help="bad名单txt（默认 out-root/export_check_bad_bags.txt）")
    parser.add_argument("--extract-script", required=True, help="解包脚本路径（exact_bag_png_mutil_process_*.py）")
    parser.add_argument("--check-script", default=None, help="统计脚本路径（check_export_folders.py，可选）")
    parser.add_argument("--lidar-topic", default="/sensor/lidar_ml/multi_scan", help="lidar话题名")
    parser.add_argument("--expected", type=int, default=300, help="每个相机期望帧数")
    parser.add_argument("--match-strategy", default="index", choices=["index", "nearest"], help="相机与lidar匹配方式")
    parser.add_argument("--png-compression", type=int, default=3, help="PNG压缩等级0-9")
    parser.add_argument("--dry-run", action="store_true", help="只打印不执行")
    args = parser.parse_args()

    bag_dir = Path(args.bag_dir).expanduser().resolve()
    out_root = Path(args.out_root).expanduser().resolve()
    extract_script = Path(args.extract_script).expanduser().resolve()
    check_script = Path(args.check_script).expanduser().resolve() if args.check_script else None

    if not bag_dir.exists():
        raise FileNotFoundError(str(bag_dir))
    if not out_root.exists():
        raise FileNotFoundError(str(out_root))
    if not extract_script.exists():
        raise FileNotFoundError(str(extract_script))

    bad_list = Path(args.bad_list).expanduser().resolve() if args.bad_list else (out_root / "export_check_bad_bags.txt")
    if not bad_list.exists():
        raise FileNotFoundError(str(bad_list))

    names = _read_bag_names(bad_list)
    if not names:
        print("bad list empty, nothing to do")
        return

    py = sys.executable
    rerun_ok = 0
    rerun_fail = 0

    for i, name in enumerate(names, 1):
        if not _safe_bag_name(name):
            print(f"[{i}/{len(names)}] skip invalid name: {name}")
            rerun_fail += 1
            continue

        bag_path = bag_dir / f"{name}.bag"
        out_dir = out_root / name

        if not bag_path.exists():
            print(f"[{i}/{len(names)}] missing bag: {bag_path}")
            rerun_fail += 1
            continue

        print(f"[{i}/{len(names)}] rerun: {name}")
        if args.dry_run:
            print(f"  rm -rf {out_dir}")
        else:
            _rm_tree(out_dir)

        cmd = [
            py,
            str(extract_script),
            "--mode",
            "single",
            "--path",
            str(bag_path),
            "--save-dir",
            str(out_root),
            "--use-lidar-timestamp",
            "--lidar-topic",
            args.lidar_topic,
            "--match-strategy",
            args.match_strategy,
            "--expected-per-camera",
            str(int(args.expected)),
            "--enforce-fixed-count",
            "--png-compression",
            str(int(args.png_compression)),
        ]

        if args.dry_run:
            print("  " + " ".join(cmd))
            rerun_ok += 1
            continue

        try:
            _run(cmd)
            rerun_ok += 1
        except Exception as e:
            print(f"  failed: {e}")
            rerun_fail += 1

    print(f"done. ok={rerun_ok} fail={rerun_fail}")

    if check_script:
        if not check_script.exists():
            print(f"check script not found: {check_script}")
            return
        cmd_check = [
            py,
            str(check_script),
            "--root",
            str(out_root),
            "--expected",
            str(int(args.expected)),
        ]
        if args.dry_run:
            print("check: " + " ".join(cmd_check))
        else:
            _run(cmd_check)


if __name__ == "__main__":
    main()

