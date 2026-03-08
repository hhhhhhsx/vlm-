#!/usr/bin/env python3
"""Bag 级别评测：按时间间隔抽帧，判断每个 bag 是否包含正样本。

支持两种抽帧方式:
  - 按时间间隔 (默认 1 秒)
  - 按帧数间隔 (每 N 帧取 1 帧)

支持两种匹配模式:
  - CLASSES 关键词匹配 (模型输出包含任意关键词即为 True)
  - 字典解析 (解析 "施工占道: 是/否" 格式)
"""
import argparse
import re
import os
import sys
from pathlib import Path

import openpyxl

# 默认关键词类别
CLASSES = {"施工占道", "交通管制", "锥桶占道", "水马占道", "锥桶水马占道"}


def _col_to_index(col):
    """列标识转索引: 支持列字母(A,B)、数字(1,2)、表头名称。"""
    if col is None:
        return None
    if isinstance(col, int):
        return col
    col = str(col).strip()
    if col.isdigit():
        return int(col)
    # 列字母 (仅限 ASCII 字母，避免中文被误判)
    if col.isascii() and col.isalpha():
        n = 0
        for ch in col.upper():
            n = n * 26 + (ord(ch) - 64)
        return n
    return None  # 表头名称需要运行时解析


def _resolve_col(ws, col_spec, row=1):
    """解析列规格，支持表头名称查找。"""
    idx = _col_to_index(col_spec)
    if idx is not None:
        return idx
    # 按表头名称查找
    header = str(col_spec).strip()
    for c in range(1, ws.max_column + 1):
        cell_val = ws.cell(row=row, column=c).value
        if cell_val and str(cell_val).strip() == header:
            return c
    return None


def _parse_timestamp(value):
    """从图片名称中解析时间戳 (如 0000005963.261313.png -> 5963.261313)。"""
    if value is None:
        return None
    s = str(value)
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


def _is_match_classes(value, classes=None):
    """关键词匹配: 模型输出包含任意类别关键词即为 True。"""
    if not isinstance(value, str):
        return False
    text = value.strip()
    cls_set = classes or CLASSES
    return any(cls in text for cls in cls_set)


def _parse_dict_result(value, target_key="施工占道"):
    """字典解析: 解析 "施工占道: 是/否" 格式。"""
    if value is None:
        return None
    text = str(value)
    pattern = rf"(?:['\"])?{re.escape(target_key)}(?:['\"])?\s*[:：]\s*(?:['\"])?(是|否)(?:['\"])?"
    m = re.search(pattern, text)
    if not m:
        return None
    return m.group(1) == "是"


def _ensure_header(ws, header):
    """确保表头存在，返回列索引。"""
    # 安全扫描: 只扫描实际有值的列，最多 100 列
    max_scan = min(ws.max_column + 1, 100)
    last_used = 0
    for c in range(1, max_scan):
        v = ws.cell(row=1, column=c).value
        if v == header:
            return c
        if v is not None:
            last_used = c
    col = last_used + 1
    ws.cell(row=1, column=col, value=header)
    return col


def sample_by_interval(items, interval_sec):
    """按时间间隔抽帧。
    
    Args:
        items: [(timestamp, row_idx), ...]，已按时间戳排序
        interval_sec: 抽帧间隔（秒）
    
    Returns:
        set: 被选中的行索引集合
    """
    selected = set()
    last_ts = None
    for ts, r in items:
        if last_ts is None or (ts - last_ts) >= interval_sec:
            selected.add(r)
            last_ts = ts
    return selected


def sample_by_frame_count(items, every_n):
    """按帧数间隔抽帧。
    
    Args:
        items: [(timestamp, row_idx), ...]，已按时间戳排序
        every_n: 每 N 帧取 1 帧
    
    Returns:
        set: 被选中的行索引集合
    """
    selected = set()
    for idx, (_, r) in enumerate(items):
        if idx % every_n == 0:
            selected.add(r)
    return selected


def convert(
    xlsx_path,
    bag_col="A",
    image_col="B",
    model_col="E",
    sample_interval=1.0,
    sample_mode="time",  # "time" 或 "frame"
    match_mode="classes",  # "classes" 或 "dict"
    target_key="施工占道",
    new_col_header=None,
    sheet_name=None,
    _workbook=None,
    _save=True,
):
    """Bag 级别布尔转换主函数。
    
    Args:
        xlsx_path: Excel 文件路径
        bag_col: bag 名称列
        image_col: 图片名称列（用于解析时间戳）
        model_col: 模型推理结果列
        sample_interval: 抽帧间隔（时间模式为秒，帧数模式为帧数）
        sample_mode: "time" 按时间间隔，"frame" 按帧数间隔
        match_mode: "classes" 关键词匹配，"dict" 字典解析
        target_key: 字典解析模式下的目标键
        new_col_header: 新列表头名称
        sheet_name: 指定工作表名称（空则处理所有）
        _workbook: 外部传入的已打开 workbook（避免重复开关文件）
        _save: 是否在结束时保存文件（配合 _workbook 使用）
    
    Returns:
        tuple: (统计信息 dict, workbook 对象)
    """
    wb = _workbook if _workbook is not None else openpyxl.load_workbook(xlsx_path)
    
    # 确定工作表
    if sheet_name and sheet_name in wb.sheetnames:
        sheets = [wb[sheet_name]]
    else:
        sheets = [wb[name] for name in wb.sheetnames]
    
    # 默认表头
    if new_col_header is None:
        if sample_mode == "time":
            new_col_header = f"模型推理_每{sample_interval}秒"
        else:
            new_col_header = f"模型推理_每{int(sample_interval)}帧"
    
    results = {}
    
    for ws in sheets:
        # 解析列索引
        bag_col_idx = _resolve_col(ws, bag_col)
        image_col_idx = _resolve_col(ws, image_col)
        model_col_idx = _resolve_col(ws, model_col)
        
        if not all([bag_col_idx, image_col_idx, model_col_idx]):
            print(f"警告: 工作表 '{ws.title}' 列解析失败，跳过")
            continue
        
        new_col = _ensure_header(ws, new_col_header)
        
        # 按 bag 分组收集行
        rows_by_bag = {}
        for r in range(2, ws.max_row + 1):
            bag_val = ws.cell(row=r, column=bag_col_idx).value
            img_val = ws.cell(row=r, column=image_col_idx).value
            ts = _parse_timestamp(img_val)
            
            if ts is None or bag_val is None or str(bag_val).strip() == "":
                continue  # 跳过无效行，不写入 None
            
            key = str(bag_val).strip()
            rows_by_bag.setdefault(key, []).append((ts, r))
        
        # 抽帧
        selected_rows = set()
        for bag_key, items in rows_by_bag.items():
            items.sort(key=lambda x: x[0])  # 按时间戳排序
            if sample_mode == "time":
                selected = sample_by_interval(items, sample_interval)
            else:
                selected = sample_by_frame_count(items, int(sample_interval))
            selected_rows.update(selected)
        
        # 判定并写入结果
        true_count = 0
        false_count = 0
        for r in range(2, ws.max_row + 1):
            if r not in selected_rows:
                continue  # 未选中的行不写入，避免 None 破坏工作表维度
            
            model_val = ws.cell(row=r, column=model_col_idx).value
            
            if match_mode == "dict":
                parsed = _parse_dict_result(model_val, target_key)
                if parsed is None:
                    ws.cell(row=r, column=new_col, value=None)
                    continue
                result = bool(parsed)
            else:  # classes
                if model_val is None or str(model_val).strip() == "":
                    result = False
                else:
                    result = _is_match_classes(model_val)
            
            ws.cell(row=r, column=new_col, value=result)
            if result:
                true_count += 1
            else:
                false_count += 1
        
        results[ws.title] = {
            "total": ws.max_row - 1,
            "sampled": len(selected_rows),
            "true_count": true_count,
            "false_count": false_count,
            "bags": len(rows_by_bag),
        }
    
    if _save:
        wb.save(xlsx_path)
    return results, wb


def compute_bag_level_metrics(xlsx_path, bag_col, bool_col, human_col=None, sheet_name=None):
    """计算 bag 级别指标：每个 bag 只要有一个 True 就算 bag 为 True。
    
    Args:
        xlsx_path: Excel 文件路径
        bag_col: bag 名称列
        bool_col: 模型布尔结果列
        human_col: 人工标注布尔列（可选，用于计算准确率）
        sheet_name: 工作表名称
    
    Returns:
        dict: {bag_name: {"model": True/False, "human": True/False/None}}
    """
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    
    if sheet_name and sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
    else:
        ws = wb.active
    
    bag_col_idx = _resolve_col(ws, bag_col)
    bool_col_idx = _resolve_col(ws, bool_col)
    human_col_idx = _resolve_col(ws, human_col) if human_col else None
    
    bag_results = {}
    
    for r in range(2, ws.max_row + 1):
        bag_val = ws.cell(row=r, column=bag_col_idx).value
        if bag_val is None:
            continue
        bag_name = str(bag_val).strip()
        if not bag_name:
            continue
        
        model_val = ws.cell(row=r, column=bool_col_idx).value
        human_val = ws.cell(row=r, column=human_col_idx).value if human_col_idx else None
        
        if bag_name not in bag_results:
            bag_results[bag_name] = {"model": False, "human": None}
        
        # 只要有一个 True，整个 bag 就是 True
        if model_val is True:
            bag_results[bag_name]["model"] = True
        if human_val is True:
            bag_results[bag_name]["human"] = True
        elif human_val is False and bag_results[bag_name]["human"] is None:
            bag_results[bag_name]["human"] = False
    
    return bag_results


def main():
    parser = argparse.ArgumentParser(
        description="Bag 级别评测：按时间/帧数间隔抽帧，判断模型推理结果",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 每 1 秒抽 1 帧，关键词匹配模式
  python label_to_bool_bag_level.py --xlsx result.xlsx --interval 1.0

  # 每 10 帧抽 1 帧
  python label_to_bool_bag_level.py --xlsx result.xlsx --interval 10 --sample-mode frame

  # 字典解析模式
  python label_to_bool_bag_level.py --xlsx result.xlsx --match-mode dict --target-key "施工占道"
""",
    )
    
    parser.add_argument("--xlsx", required=True, help="Excel 文件路径")
    parser.add_argument("--bag-col", default="A", help="bag 名称列 (默认 A)")
    parser.add_argument("--image-col", default="B", help="图片名称列 (默认 B)")
    parser.add_argument("--model-col", default="E", help="模型推理结果列 (默认 E)")
    parser.add_argument("--interval", type=float, default=1.0,
                        help="抽帧间隔 (时间模式为秒，帧数模式为帧数，默认 1.0)")
    parser.add_argument("--sample-mode", choices=["time", "frame"], default="time",
                        help="抽帧模式: time 按时间间隔，frame 按帧数间隔 (默认 time)")
    parser.add_argument("--match-mode", choices=["classes", "dict"], default="classes",
                        help="匹配模式: classes 关键词匹配，dict 字典解析 (默认 classes)")
    parser.add_argument("--target-key", default="施工占道",
                        help="字典解析模式下的目标键 (默认 '施工占道')")
    parser.add_argument("--header", help="新列表头名称 (默认自动生成)")
    parser.add_argument("--sheet", help="指定工作表名称 (默认处理所有)")
    
    args = parser.parse_args()
    
    if not os.path.exists(args.xlsx):
        print(f"文件不存在: {args.xlsx}", file=sys.stderr)
        sys.exit(1)
    
    results, _ = convert(
        xlsx_path=args.xlsx,
        bag_col=args.bag_col,
        image_col=args.image_col,
        model_col=args.model_col,
        sample_interval=args.interval,
        sample_mode=args.sample_mode,
        match_mode=args.match_mode,
        target_key=args.target_key,
        new_col_header=args.header,
        sheet_name=args.sheet,
    )
    
    print("=" * 50)
    print("Bag 级别抽帧处理完成")
    print("=" * 50)
    for sheet, stats in results.items():
        print(f"工作表: {sheet}")
        print(f"  总行数: {stats['total']}, Bag 数: {stats['bags']}")
        print(f"  抽样帧数: {stats['sampled']}")
        print(f"  True: {stats['true_count']}, False: {stats['false_count']}")
    print("=" * 50)


if __name__ == "__main__":
    main()
