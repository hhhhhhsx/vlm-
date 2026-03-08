"""统计 VLM 推理耗时：总耗时、每个 bag 耗时、每张图平均耗时。

计算方式: 总耗时 = 所有帧 latency 之和, 每帧平均 = 总耗时 / 帧数。

用法:
  python latency_stats.py result.json
  python latency_stats.py result.json --output latency_report.xlsx
"""
import argparse
import json
import os
import sys


def extract_bag_name(path):
    """从图片路径中提取 bag 名称。"""
    parts = str(path).replace("\\", "/").split("/")
    try:
        if "vlm_bag" in parts:
            idx = parts.index("vlm_bag")
            if idx + 1 < len(parts):
                return parts[idx + 1]
    except ValueError:
        pass
    return "Unknown"


def _fmt_duration(ms):
    """将毫秒格式化为可读时间字符串。"""
    if ms < 1000:
        return f"{ms:.2f} ms"
    s = ms / 1000
    if s < 60:
        return f"{s:.2f} s"
    m = int(s // 60)
    sec = s % 60
    return f"{m}m {sec:.1f}s"


def load_records(json_path):
    """从推理结果 JSON 中提取每张图片的延迟信息。"""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    responses = data.get("responses", [])
    records = []
    for resp in responses:
        latency = resp.get("infecenced_latency")
        if latency is None:
            latency = resp.get("inferenced_latency")
        if latency is None:
            continue

        wide_path = resp.get("wide", "")
        far_path = resp.get("far", "")
        path = wide_path or far_path
        bag_name = extract_bag_name(path)
        image_name = os.path.basename(path) if path else ""

        records.append({
            "bag_name": bag_name,
            "image_name": image_name,
            "latency_ms": float(latency),
        })

    return records


def analyze(json_path, output_xlsx=None, by_bag=True):
    """分析推理耗时。

    Returns:
        dict: {
            "overall": {"total_frames", "total_ms", "total_s", "avg_ms"},
            "by_bag": {bag: {"frames", "total_ms", "total_s", "avg_ms"}, ...},
        }
    """
    records = load_records(json_path)
    if not records:
        print("未找到延迟数据")
        return {"overall": {}, "by_bag": {}}

    # --- 总体统计 ---
    total_frames = len(records)
    total_ms = sum(r["latency_ms"] for r in records)
    total_s = total_ms / 1000
    avg_ms = total_ms / total_frames

    overall = {
        "total_frames": total_frames,
        "total_ms": round(total_ms, 2),
        "total_s": round(total_s, 2),
        "avg_ms": round(avg_ms, 2),
    }

    print(f"\n{'=' * 50}")
    print(f"  总体推理耗时")
    print(f"{'=' * 50}")
    print(f"  总帧数:        {total_frames}")
    print(f"  总耗时:        {_fmt_duration(total_ms)}")
    print(f"  每帧平均耗时:  {avg_ms:.2f} ms")

    # --- 按 bag 分组 ---
    bag_groups = {}
    for r in records:
        bag_groups.setdefault(r["bag_name"], []).append(r["latency_ms"])

    bag_stats = {}
    for bag_name in sorted(bag_groups):
        latencies = bag_groups[bag_name]
        frames = len(latencies)
        bag_total_ms = sum(latencies)
        bag_avg_ms = bag_total_ms / frames

        bag_stats[bag_name] = {
            "frames": frames,
            "total_ms": round(bag_total_ms, 2),
            "total_s": round(bag_total_ms / 1000, 2),
            "avg_ms": round(bag_avg_ms, 2),
        }

    if by_bag:
        print(f"\n{'=' * 50}")
        print(f"  每个 Bag 耗时")
        print(f"{'=' * 50}")
        for bag_name, s in bag_stats.items():
            print(f"  {bag_name}: {s['frames']} 帧, "
                  f"耗时 {_fmt_duration(s['total_ms'])}, "
                  f"每帧 {s['avg_ms']:.2f} ms")

    # --- 导出 Excel ---
    if output_xlsx:
        _export_excel(records, overall, bag_stats, output_xlsx)

    return {"overall": overall, "by_bag": bag_stats}


def _export_excel(records, overall, bag_stats, output_path):
    """将耗时统计导出到 Excel。"""
    import openpyxl

    wb = openpyxl.Workbook()
    bold = openpyxl.styles.Font(bold=True)

    # Sheet 1: 总体统计
    ws = wb.active
    ws.title = "总体统计"
    ws.append(["指标", "值"])
    ws.append(["总帧数", overall["total_frames"]])
    ws.append(["总耗时 (ms)", overall["total_ms"]])
    ws.append(["总耗时 (s)", overall["total_s"]])
    ws.append(["每帧平均耗时 (ms)", overall["avg_ms"]])
    for cell in ws[1]:
        cell.font = bold
    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 16

    # Sheet 2: 按 Bag 统计
    ws_bag = wb.create_sheet("按Bag统计")
    ws_bag.append(["bag_name", "帧数", "总耗时(ms)", "总耗时(s)", "每帧平均(ms)"])
    for cell in ws_bag[1]:
        cell.font = bold
    for bag_name, s in bag_stats.items():
        ws_bag.append([bag_name, s["frames"], s["total_ms"], s["total_s"], s["avg_ms"]])
    ws_bag.column_dimensions["A"].width = 40
    for col in "BCDE":
        ws_bag.column_dimensions[col].width = 16

    # Sheet 3: 每帧明细
    ws_detail = wb.create_sheet("每帧明细")
    ws_detail.append(["bag_name", "image_name", "耗时(ms)"])
    for cell in ws_detail[1]:
        cell.font = bold
    for r in records:
        ws_detail.append([r["bag_name"], r["image_name"], r["latency_ms"]])
    ws_detail.column_dimensions["A"].width = 40
    ws_detail.column_dimensions["B"].width = 25
    ws_detail.column_dimensions["C"].width = 15

    wb.save(output_path)
    print(f"\n耗时统计已导出: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="统计 VLM 推理耗时：总耗时、每个 Bag 耗时、每帧平均耗时"
    )
    parser.add_argument("json_path", help="推理结果 JSON 文件路径")
    parser.add_argument("--output", "-o", default=None,
                        help="输出 Excel 文件路径 (可选)")
    args = parser.parse_args()

    if not os.path.exists(args.json_path):
        print(f"文件不存在: {args.json_path}", file=sys.stderr)
        sys.exit(1)

    analyze(args.json_path, output_xlsx=args.output)


if __name__ == "__main__":
    main()
