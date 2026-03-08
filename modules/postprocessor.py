import logging
import os
import re
import sys

# 将项目根目录加入 sys.path，以便 import 同级脚本
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import openpyxl
import json_to_excel
import merge_human_labels
import label_to_bool
import label_to_bool_bag_level
import metrics_eval
import latency_stats

logger = logging.getLogger("vlm_eval_pipeline")

# 正例类别关键词
CLASSES = {"施工占道", "交通管制", "锥桶占道", "水马占道", "锥桶水马占道"}


# ============ 工具函数 ============

def _get_headers(xlsx_path, sheet_name=""):
    """读取 Excel 第一行表头，返回 {列名: 列号} 字典。"""
    wb = openpyxl.load_workbook(xlsx_path, read_only=True)
    if sheet_name and sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
    else:
        ws = wb[wb.sheetnames[0]]
    headers = {}
    for c in range(1, ws.max_column + 1):
        hv = ws.cell(row=1, column=c).value
        if hv is not None:
            headers[str(hv).strip()] = c
    wb.close()
    return headers


def _make_matcher(match_mode, target_key="施工占道"):
    """创建匹配函数，返回 True/False/None。"""
    def _match_classes(value):
        if not isinstance(value, str) or not value.strip():
            return None
        return any(cls in value for cls in CLASSES)

    def _match_dict(value):
        if value is None:
            return None
        text = str(value)
        if not text.strip():
            return None
        pattern = rf"(?:['\"])?{re.escape(target_key)}(?:['\"])?\s*[:：]\s*(?:['\"])?(是|否)(?:['\"])?"
        m = re.search(pattern, text)
        if m:
            return m.group(1) == "是"
        # 备用: 检查 "交通: xxx" 中是否包含目标关键词
        m2 = re.search(r"(?:['\"])?交通(?:['\"])?\s*[:：]\s*(?:['\"])?([^\n\r`，。,;；]+)", text)
        if m2:
            traffic = m2.group(1).strip()
            if target_key in traffic:
                return True
            if traffic:
                return False
        return None

    return _match_dict if match_mode == "dict" else _match_classes


def _compute_confusion(pairs):
    """从 (human_bool, model_bool) 对列表计算混淆矩阵和指标。

    Args:
        pairs: list of (human_bool_or_None, model_bool_or_None)

    Returns:
        dict: 与 metrics_eval.evaluate() 返回格式一致
    """
    tp = fp = tn = fn = skip = 0
    for h, m in pairs:
        if h is None or m is None:
            skip += 1
            continue
        if h and m:
            tp += 1
        elif h and not m:
            fn += 1
        elif not h and m:
            fp += 1
        else:
            tn += 1

    total = tp + fp + tn + fn
    accuracy = round((tp + tn) / total * 100, 2) if total else 0
    precision = round(tp / (tp + fp) * 100, 2) if (tp + fp) else 0
    recall = round(tp / (tp + fn) * 100, 2) if (tp + fn) else 0
    fpr = round(fp / (fp + tn) * 100, 2) if (fp + tn) else 0
    fnr = round(fn / (fn + tp) * 100, 2) if (fn + tp) else 0

    return {
        "tp": tp, "fp": fp, "tn": tn, "fn": fn, "skip": skip,
        "准确率(Accuracy)": accuracy,
        "精确率(Precision)": precision,
        "召回率(Recall)": recall,
        "误检率(FPR/误报率)": fpr,
        "漏检率(FNR/漏报率)": fnr,
    }


# ============ 旧版流水线(保留兼容) ============


def run_postprocess_pipeline(result_json_path, output_dir, human_labels_xlsx,
                             match_mode="classes"):
    """执行完整的后处理流水线。

    步骤:
      1. JSON -> Excel
      2. 合并人工标注
      3. 标签转布尔
      4. 计算评测指标

    Args:
        result_json_path: 推理结果 JSON 文件路径
        output_dir: 输出目录
        human_labels_xlsx: 人工标注总表路径
        match_mode: "classes" 关键词匹配 (xl), "dict" 字典解析 (lrb)

    Returns:
        dict: 评测指标字典
    """
    os.makedirs(output_dir, exist_ok=True)

    raw_xlsx = os.path.join(output_dir, "01_result_raw.xlsx")
    labeled_xlsx = os.path.join(output_dir, "02_result_with_labels.xlsx")
    bool_xlsx = os.path.join(output_dir, "03_result_with_bool.xlsx")
    latency_xlsx = os.path.join(output_dir, "04_latency_stats.xlsx")
    report_path = os.path.join(output_dir, "metrics_report.txt")

    # ---- Step 1: JSON -> Excel ----
    logger.info("[1/4] JSON 转 Excel: %s", result_json_path)
    json_to_excel.convert(
        input_json_paths=[result_json_path],
        output_xlsx=raw_xlsx,
    )
    logger.info("  -> 输出: %s", raw_xlsx)

    # ---- Step 2: 合并人工标注 ----
    logger.info("[2/4] 合并人工标注: %s", human_labels_xlsx)
    merge_result = merge_human_labels.merge(
        target_xlsx=raw_xlsx,
        source_xlsx=human_labels_xlsx,
        output_xlsx=labeled_xlsx,
    )
    logger.info("  -> 匹配 %d/%d 行, 输出: %s",
                merge_result["matched"], merge_result["total"], labeled_xlsx)

    # ---- Step 3: 标签转布尔 ----
    logger.info("[3/4] 标签转布尔值 (match_mode=%s)", match_mode)
    # 动态查找列位置
    headers = _get_headers(labeled_xlsx)
    logger.info("  -> 当前表头: %s", headers)

    # 查找第一个"人工标注"列（交通相关）
    human_col_name = None
    for h in headers:
        if "人工标注" in h:
            human_col_name = h
            break
    if human_col_name is None:
        raise RuntimeError("合并后的 Excel 中找不到人工标注列")

    # 查找 inferenced_result 列
    model_col_name = None
    for h in headers:
        if "inferenced_result" in h:
            model_col_name = h
            break
    if model_col_name is None:
        raise RuntimeError("合并后的 Excel 中找不到 inferenced_result 列")

    written = label_to_bool.convert(
        xlsx_path=labeled_xlsx,
        human_source_col=human_col_name,
        model_source_col=model_col_name,
        output_xlsx=bool_xlsx,
        match_mode=match_mode,
    )
    logger.info("  -> 写入 %d 个布尔值, 输出: %s", written, bool_xlsx)

    # ---- Step 4: 计算评测指标 ----
    logger.info("[4/4] 计算评测指标")
    # label_to_bool 在源列右侧+1列写入布尔值
    # 需要重新读取表头来找到布尔列位置
    bool_headers = _get_headers(bool_xlsx)
    logger.info("  -> 布尔转换后表头: %s", bool_headers)

    # 查找人工标注的 bool 列 (在人工标注列右侧)
    human_col_idx = bool_headers.get(human_col_name)
    human_bool_col = human_col_idx + 1 if human_col_idx else None

    # 查找模型推理的 bool 列 (在 inferenced_result 列右侧)
    model_col_idx = bool_headers.get(model_col_name)
    model_bool_col = model_col_idx + 1 if model_col_idx else None

    if not human_bool_col or not model_bool_col:
        raise RuntimeError(
            f"无法定位布尔列: human_bool_col={human_bool_col}, "
            f"model_bool_col={model_bool_col}"
        )

    logger.info("  -> 人工标注bool列: %d, 模型推理bool列: %d",
                human_bool_col, model_bool_col)

    metrics = metrics_eval.evaluate(
        xlsx_path=bool_xlsx,
        human_col=human_bool_col,
        model_col=model_bool_col,
    )

    # 写入指标报告
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("VLM 评测指标报告\n")
        f.write("=" * 40 + "\n")
        f.write(f"sheet: {metrics['sheet']}\n")
        f.write(f"TP={metrics['tp']} FP={metrics['fp']} "
                f"TN={metrics['tn']} FN={metrics['fn']} "
                f"Skip={metrics['skip']}\n")
        f.write("-" * 40 + "\n")
        for key in ["准确率(Accuracy)", "精确率(Precision)", "召回率(Recall)",
                    "误检率(FPR/误报率)", "漏检率(FNR/漏报率)"]:
            f.write(f"{key}: {metrics[key]}%\n")

    logger.info("  -> 指标报告: %s", report_path)

    # ---- Step 5: 推理耗时统计 ----
    logger.info("[5/5] 推理耗时统计")
    latency_result = latency_stats.analyze(
        json_path=result_json_path,
        output_xlsx=latency_xlsx,
        by_bag=True,
    )
    if latency_result["overall"]:
        metrics["latency"] = latency_result["overall"]
        metrics["latency_by_bag"] = latency_result["by_bag"]
        logger.info("  -> 总耗时: %.2f s, 每帧平均: %.2f ms, 输出: %s",
                    latency_result["overall"].get("total_s", 0),
                    latency_result["overall"].get("avg_ms", 0), latency_xlsx)

        # 追加耗时信息到报告
        with open(report_path, "a", encoding="utf-8") as f:
            s = latency_result["overall"]
            f.write("\n推理耗时统计\n")
            f.write("=" * 40 + "\n")
            f.write(f"总帧数: {s['total_frames']}\n")
            f.write(f"总耗时: {s['total_ms']:.2f} ms ({s['total_s']:.2f} s)\n")
            f.write(f"每帧平均耗时: {s['avg_ms']:.2f} ms\n")
            f.write("\n每个 Bag 耗时:\n")
            f.write("-" * 40 + "\n")
            for bag_name, bs in latency_result["by_bag"].items():
                f.write(f"  {bag_name}: {bs['frames']} 帧, "
                        f"耗时 {bs['total_s']:.2f}s, "
                        f"每帧 {bs['avg_ms']:.2f}ms\n")

    return metrics


def run_bag_level_pipeline(
    result_json_path,
    output_dir,
    human_labels_xlsx,
    sample_interval=1.0,
    sample_mode="time",
    match_mode="classes",
    progress_callback=None,
):
    """执行后处理流水线 - 产出单个双sheet Excel + 双重指标。

    输出:
      - 推理结果统计.xlsx  (sheet "推理结果" + sheet "耗时统计")
      - metrics.json
      - metrics_report.txt

    Args:
        result_json_path: 推理结果 JSON 文件路径
        output_dir: 输出目录
        human_labels_xlsx: 人工标注总表路径
        sample_interval: 抽帧间隔
        sample_mode: "time" 按时间间隔，"frame" 按帧数间隔
        match_mode: "classes" 关键词匹配，"dict" 字典解析
        progress_callback: 可选进度回调 fn(step, message, progress_float)

    Returns:
        dict: 评测指标字典 {frame_level, bag_level, latency, ...}
    """
    def _cb(step, msg, pct):
        if progress_callback:
            progress_callback(step, msg, pct)

    os.makedirs(output_dir, exist_ok=True)

    raw_xlsx = os.path.join(output_dir, "01_result_raw.xlsx")
    labeled_xlsx = os.path.join(output_dir, "02_result_with_labels.xlsx")
    final_xlsx = os.path.join(output_dir, "推理结果统计.xlsx")
    report_path = os.path.join(output_dir, "metrics_report.txt")

    matcher = _make_matcher(match_mode)

    # ---- Step 1: JSON -> Excel ----
    _cb("json_to_excel", "JSON 转 Excel...", 0.05)
    logger.info("[1/7] JSON 转 Excel: %s", result_json_path)
    json_to_excel.convert(
        input_json_paths=[result_json_path],
        output_xlsx=raw_xlsx,
    )
    logger.info("  -> 输出: %s", raw_xlsx)

    # ---- Step 2: 合并人工标注 ----
    _cb("merge_labels", "合并人工标注...", 0.15)
    logger.info("[2/7] 合并人工标注: %s", human_labels_xlsx)
    merge_result = merge_human_labels.merge(
        target_xlsx=raw_xlsx,
        source_xlsx=human_labels_xlsx,
        output_xlsx=labeled_xlsx,
    )
    logger.info("  -> 匹配 %d/%d 行, 输出: %s",
                merge_result["matched"], merge_result["total"], labeled_xlsx)

    # ---- Step 3: 读取数据并构建最终 Excel ----
    _cb("read_data", "读取标注数据...", 0.25)
    logger.info("[3/7] 构建最终 Excel (读取标注数据)")
    headers = _get_headers(labeled_xlsx)
    logger.info("  -> 当前表头: %s", headers)

    # 查找人工标注列 - 分别查找文本列和布尔列
    human_text_col_name = None  # 人工标注结果（文本如"畅通"）
    human_bool_col_name = None  # 人工标注判断结果（布尔True/False）
    human_is_bool = False
    for h in headers:
        if "人工标注判断" in h or "判断结果" in h:
            human_bool_col_name = h
        elif "人工标注" in h:
            human_text_col_name = h
    
    # 如果只有布尔列，用布尔列作为文本列
    if human_bool_col_name and not human_text_col_name:
        human_text_col_name = human_bool_col_name
        human_is_bool = True
    # 如果有布尔列，优先用布尔列做判断
    elif human_bool_col_name:
        human_is_bool = True
    # 如果只有文本列，用文本列做判断
    elif human_text_col_name:
        human_is_bool = False
    else:
        raise RuntimeError("合并后的 Excel 中找不到人工标注列")
    
    # 用于判断的列
    human_col_name = human_bool_col_name if human_bool_col_name else human_text_col_name
    logger.info("  -> 人工标注文本列: %s, 布尔列: %s (is_bool=%s)", 
                human_text_col_name, human_bool_col_name, human_is_bool)

    # 查找 inferenced_result 列
    model_col_name = None
    for h in headers:
        if "inferenced_result" in h:
            model_col_name = h
            break
    if model_col_name is None:
        raise RuntimeError("合并后的 Excel 中找不到 inferenced_result 列")

    # 读取 02 文件所有数据到内存
    wb_src = openpyxl.load_workbook(labeled_xlsx, read_only=True)
    ws_src = wb_src[wb_src.sheetnames[0]]

    bag_col_idx = headers.get("bag_name")
    image_col_idx = headers.get("image_name")
    human_text_col_idx = headers.get(human_text_col_name) if human_text_col_name else None
    human_bool_col_idx = headers.get(human_bool_col_name) if human_bool_col_name else None
    model_col_idx = headers.get(model_col_name)

    # 使用 iter_rows 顺序读取 (read_only 模式下 cell() 随机访问极慢)
    rows_data = []
    all_human_text = []  # 保存人工标注原始文本
    for row in ws_src.iter_rows(min_row=2, values_only=False):
        bag = row[bag_col_idx - 1].value if bag_col_idx else None
        img = row[image_col_idx - 1].value if image_col_idx else None
        # 读取人工标注文本（用于显示）
        human_text = row[human_text_col_idx - 1].value if human_text_col_idx else None
        # 读取人工标注布尔值（用于判断）
        human_bool_raw = row[human_bool_col_idx - 1].value if human_bool_col_idx else None
        # 如果没有单独的布尔列，用文本列作为判断依据
        human_raw = human_bool_raw if human_bool_col_idx else human_text
        model_raw = row[model_col_idx - 1].value if model_col_idx else None
        rows_data.append((
            str(bag).strip() if bag is not None else "",
            str(img).strip() if img is not None else "",
            str(human_raw).strip() if human_raw is not None else "",
            str(model_raw).strip() if model_raw is not None else "",
        ))
        all_human_text.append(str(human_text).strip() if human_text is not None else "")
    wb_src.close()
    logger.info("  -> 读取 %d 行数据", len(rows_data))

    # ---- Step 4: 全量帧布尔转换 ----
    _cb("bool_convert", "全量帧布尔转换...", 0.40)
    logger.info("[4/7] 全量帧布尔转换 (match_mode=%s, human_is_bool=%s)", match_mode, human_is_bool)

    def _parse_bool_str(s):
        """直接解析布尔字符串 True/False"""
        if s is None or s == "":
            return None
        sl = s.strip().lower()
        if sl == "true":
            return True
        elif sl == "false":
            return False
        return None

    # 对每行计算: 人工标注_bool, 模型推理_bool
    all_human_bool = []
    all_model_bool = []
    for bag, img, human_raw, model_raw in rows_data:
        # 人工标注：如果列已经是布尔值，直接解析；否则用 matcher
        if human_is_bool:
            h_bool = _parse_bool_str(human_raw)
        else:
            h_bool = matcher(human_raw)
        m_bool = matcher(model_raw)
        all_human_bool.append(h_bool)
        all_model_bool.append(m_bool)

    # 统计人工标注和模型推理的分布
    human_true = sum(1 for b in all_human_bool if b is True)
    human_false = sum(1 for b in all_human_bool if b is False)
    human_none = len(rows_data) - human_true - human_false
    model_true = sum(1 for b in all_model_bool if b is True)
    model_false = sum(1 for b in all_model_bool if b is False)
    model_none = len(rows_data) - model_true - model_false
    logger.info("  -> 全量帧: %d 行", len(rows_data))
    logger.info("  -> 人工标注: True=%d, False=%d, None=%d", human_true, human_false, human_none)
    logger.info("  -> 模型推理: True=%d, False=%d, None=%d", model_true, model_false, model_none)

    # ---- Step 5: 抽帧逻辑 ----
    _cb("sampling", "Bag 级别抽帧...", 0.55)
    logger.info("[5/7] Bag 级别抽帧 (间隔=%s, 模式=%s)", sample_interval, sample_mode)

    # 按 bag 分组，收集 (timestamp, row_index)
    rows_by_bag = {}
    for idx, (bag, img, _, _) in enumerate(rows_data):
        ts = label_to_bool_bag_level._parse_timestamp(img)
        if ts is None or not bag:
            continue
        rows_by_bag.setdefault(bag, []).append((ts, idx))

    # 抽帧
    sampled_indices = set()
    for bag_key, items in rows_by_bag.items():
        items.sort(key=lambda x: x[0])
        if sample_mode == "time":
            selected = label_to_bool_bag_level.sample_by_interval(items, sample_interval)
        else:
            selected = label_to_bool_bag_level.sample_by_frame_count(items, int(sample_interval))
        sampled_indices.update(selected)

    # 构建抽帧后_bool (仅采样帧有值)
    all_sampled_bool = [None] * len(rows_data)
    for idx in sampled_indices:
        all_sampled_bool[idx] = all_model_bool[idx]

    sampled_true = sum(1 for idx in sampled_indices if all_model_bool[idx] is True)
    sampled_false = sum(1 for idx in sampled_indices if all_model_bool[idx] is False)
    logger.info("  -> 抽样 %d 帧, True=%d, False=%d",
                len(sampled_indices), sampled_true, sampled_false)

    # ---- Step 6: 计算 Frame 级指标 (全量帧) ----
    _cb("metrics", "计算评测指标...", 0.65)
    logger.info("[6/7] 计算指标")
    frame_pairs = list(zip(all_human_bool, all_model_bool))
    frame_metrics = _compute_confusion(frame_pairs)
    logger.info("  -> Frame 级: TP=%d FP=%d TN=%d FN=%d Skip=%d",
                frame_metrics["tp"], frame_metrics["fp"],
                frame_metrics["tn"], frame_metrics["fn"], frame_metrics["skip"])

    # 计算 Bag 级指标
    # bag_human_agg: 使用全量帧聚合 (任一帧人工标注为 True -> bag True)
    bag_human_agg = {}
    for idx, (bag, _, _, _) in enumerate(rows_data):
        if not bag:
            continue
        h = all_human_bool[idx]
        if h is True:
            bag_human_agg[bag] = True
        elif bag not in bag_human_agg:
            bag_human_agg[bag] = False if h is False else None

    # bag_model_agg: 使用抽帧后聚合 (任一帧模型推理为 True -> bag True)
    bag_model_agg = {}
    for idx in sampled_indices:
        bag = rows_data[idx][0]
        if not bag:
            continue
        m = all_sampled_bool[idx]
        if m is True:
            bag_model_agg[bag] = True
        elif bag not in bag_model_agg:
            bag_model_agg[bag] = False if m is False else None

    # 确保所有 bag 都有值
    all_bags = set(rows_by_bag.keys())
    for bag in all_bags:
        bag_human_agg.setdefault(bag, None)
        bag_model_agg.setdefault(bag, None)

    bag_pairs = [(bag_human_agg.get(b), bag_model_agg.get(b)) for b in sorted(all_bags)]
    bag_confusion = _compute_confusion(bag_pairs)

    total_bags = len(all_bags)
    positive_bags = sum(1 for b in all_bags if bag_model_agg.get(b) is True)
    negative_bags = sum(1 for b in all_bags if bag_model_agg.get(b) is False)

    bag_metrics = {
        **bag_confusion,
        "total_bags": total_bags,
        "positive_bags": positive_bags,
        "negative_bags": negative_bags,
        "bag_details": {b: bool(bag_model_agg.get(b)) for b in sorted(all_bags)},
    }
    logger.info("  -> Bag 级: TP=%d FP=%d TN=%d FN=%d, %d bags (%d正/%d负)",
                bag_confusion["tp"], bag_confusion["fp"],
                bag_confusion["tn"], bag_confusion["fn"],
                total_bags, positive_bags, negative_bags)

    # ---- Step 7: 构建最终 Excel ----
    _cb("excel_build", "构建最终 Excel + 耗时统计...", 0.80)
    logger.info("[7/7] 构建最终 Excel + 耗时统计")
    bold = openpyxl.styles.Font(bold=True)
    wb_final = openpyxl.Workbook()

    # -- Sheet 1: 推理结果 --
    ws_result = wb_final.active
    ws_result.title = "推理结果"
    target_headers = [
        "bag_name", "image_name", "人工标注结果", "人工标注_bool",
        "模型推理结果", "模型推理_bool", "模型推理_all_bool", "抽帧后_bool",
    ]
    ws_result.append(target_headers)
    for cell in ws_result[1]:
        cell.font = bold

    for idx, (bag, img, human_raw, model_raw) in enumerate(rows_data):
        h_bool = all_human_bool[idx]
        m_bool = all_model_bool[idx]
        s_bool = all_sampled_bool[idx]
        human_text = all_human_text[idx]  # 使用文本列的值
        # F列(模型推理_bool)只在有人工标注时才计算，无人工标注时为空
        m_bool_with_label = m_bool if h_bool is not None else None
        ws_result.append([
            bag,
            img,
            human_text if human_text else None,  # 人工标注结果使用文本
            h_bool,
            model_raw if model_raw else None,
            m_bool_with_label,  # F列: 只在有人工标注时才有值
            m_bool,             # G列: 模型推理_all_bool = 全量帧都有值
            s_bool,             # H列: 仅采样帧有值
        ])

    # 列宽
    ws_result.column_dimensions["A"].width = 40
    ws_result.column_dimensions["B"].width = 25
    ws_result.column_dimensions["C"].width = 20
    ws_result.column_dimensions["D"].width = 14
    ws_result.column_dimensions["E"].width = 40
    ws_result.column_dimensions["F"].width = 14
    ws_result.column_dimensions["G"].width = 18
    ws_result.column_dimensions["H"].width = 14

    # -- Sheet 2: 耗时统计 --
    latency_result = latency_stats.analyze(
        json_path=result_json_path,
        output_xlsx=None,  # 不单独输出文件
        by_bag=True,
    )

    ws_latency = wb_final.create_sheet("耗时统计")
    ws_latency.append(["bag_name", "帧数", "总耗时(ms)", "总耗时(s)", "每帧平均(ms)"])
    for cell in ws_latency[1]:
        cell.font = bold
    if latency_result["by_bag"]:
        for bag_name, stats in latency_result["by_bag"].items():
            ws_latency.append([
                bag_name,
                stats["frames"],
                stats["total_ms"],
                stats["total_s"],
                stats["avg_ms"],
            ])
    ws_latency.column_dimensions["A"].width = 40
    for col in "BCDE":
        ws_latency.column_dimensions[col].width = 16

    # 保存最终 Excel
    wb_final.save(final_xlsx)
    logger.info("  -> 最终输出: %s", final_xlsx)

    # ---- 合并指标 ----
    metrics = {
        "frame_level": frame_metrics,
        "bag_level": bag_metrics,
    }
    if latency_result["overall"]:
        metrics["latency"] = latency_result["overall"]
        metrics["latency_by_bag"] = latency_result["by_bag"]

    metrics["sample_mode"] = sample_mode
    metrics["sample_interval"] = sample_interval

    # ---- 写入指标报告 ----
    _cb("report", "生成指标报告...", 0.92)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("VLM 评测指标报告\n")
        f.write(f"抽帧模式: {sample_mode}, 间隔: {sample_interval}\n")
        f.write("=" * 50 + "\n\n")

        f.write("【Frame 级别评测】(全量帧 人工标注_bool vs 模型推理_bool)\n")
        f.write("-" * 50 + "\n")
        f.write(f"TP={frame_metrics['tp']} FP={frame_metrics['fp']} "
                f"TN={frame_metrics['tn']} FN={frame_metrics['fn']} "
                f"Skip={frame_metrics['skip']}\n")
        for key in ["准确率(Accuracy)", "精确率(Precision)", "召回率(Recall)",
                    "误检率(FPR/误报率)", "漏检率(FNR/漏报率)"]:
            f.write(f"  {key}: {frame_metrics[key]}%\n")

        f.write(f"\n【Bag 级别评测】(抽帧后聚合, 任一帧 True → bag True)\n")
        f.write("-" * 50 + "\n")
        f.write(f"总 Bag 数: {total_bags}\n")
        f.write(f"TP={bag_confusion['tp']} FP={bag_confusion['fp']} "
                f"TN={bag_confusion['tn']} FN={bag_confusion['fn']}\n")
        for key in ["准确率(Accuracy)", "精确率(Precision)", "召回率(Recall)",
                    "误检率(FPR/误报率)", "漏检率(FNR/漏报率)"]:
            f.write(f"  {key}: {bag_confusion[key]}%\n")
        f.write(f"\n正样本 Bag: {positive_bags}, 负样本 Bag: {negative_bags}\n")
        f.write("\nBag 明细:\n")
        for bag_name, is_positive in sorted(bag_metrics["bag_details"].items()):
            f.write(f"  {'[+]' if is_positive else '[-]'} {bag_name}\n")

        if latency_result["overall"]:
            s = latency_result["overall"]
            f.write("\n【推理耗时统计】\n")
            f.write("-" * 50 + "\n")
            f.write(f"总帧数: {s['total_frames']}\n")
            f.write(f"总耗时: {s['total_ms']:.2f} ms ({s['total_s']:.2f} s)\n")
            f.write(f"每帧平均耗时: {s['avg_ms']:.2f} ms\n")
            f.write("\n每个 Bag 耗时:\n")
            for bag_name, bs in latency_result["by_bag"].items():
                f.write(f"  {bag_name}: {bs['frames']} 帧, "
                        f"耗时 {bs['total_s']:.2f}s, "
                        f"每帧 {bs['avg_ms']:.2f}ms\n")

    logger.info("  -> 指标报告: %s", report_path)

    return metrics
