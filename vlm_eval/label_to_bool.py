from pathlib import Path
import argparse
import re
import shutil
import openpyxl

XLSX_PATH = Path(r"C:\Users\13454\Downloads\result_package_sample_fp8_xl_20260302_161443\02_result_with_labels.xlsx")
SHEET_NAME = ""
HUMAN_SOURCE_COL_LETTER = "C"
MODEL_SOURCE_COL_LETTER = "E"
CLASSES = {"施工占道", "交通管制", "锥桶占道", "水马占道", "锥桶水马占道"}

def col_letter_to_index(letter):
    t = (letter or "").strip().upper()
    if not t:
        return None
    n = 0
    for ch in t:
        if ch < "A" or ch > "Z":
            return None
        n = n * 26 + (ord(ch) - 64)
    return n

def pick_sheets(wb, sheet_name=None):
    name = sheet_name if sheet_name else SHEET_NAME
    if name and name in wb.sheetnames:
        return [wb[name]]
    return [wb[name] for name in wb.sheetnames]

def is_match(value):
    if not isinstance(value, str):
        return False
    text = value.strip()
    return any(cls in text for cls in CLASSES)


def _parse_dict_result(value, target_key="施工占道"):
    """解析字典格式输出: {"施工占道": "是", ...} 或 施工占道: 是/否。"""
    if value is None:
        return None
    text = str(value)
    # 匹配 "施工占道": "是" 或 施工占道: 是
    pattern = rf"(?:['\"])?{re.escape(target_key)}(?:['\"])?\s*[:：]\s*(?:['\"])?(是|否)(?:['\"])?"
    m = re.search(pattern, text)
    if m:
        return m.group(1) == "是"
    # 备用: 检查 "交通: xxx" 中是否包含施工占道
    m2 = re.search(r"(?:['\"])?交通(?:['\"])?\s*[:：]\s*(?:['\"])?([^\n\r`，。,;；]+)", text)
    if m2:
        traffic = m2.group(1).strip()
        if "施工占道" in traffic:
            return True
        if traffic:
            return False
    return None


def _resolve_col(ws, col_spec):
    """将列号(int)、列名(str) 或列字母转为整数列号(1-based)。"""
    if isinstance(col_spec, int):
        return col_spec
    if isinstance(col_spec, str):
        col_spec = col_spec.strip()
        # 先尝试当作列字母
        idx = col_letter_to_index(col_spec)
        if idx is not None and len(col_spec) <= 3 and col_spec.isalpha():
            return idx
        # 再尝试按表头名称查找
        for c in range(1, ws.max_column + 1):
            hv = ws.cell(row=1, column=c).value
            if hv is not None and str(hv).strip() == col_spec:
                return c
        # 模糊匹配：包含关系
        for c in range(1, ws.max_column + 1):
            hv = ws.cell(row=1, column=c).value
            if hv is not None and col_spec in str(hv).strip():
                return c
    return None


def convert(xlsx_path, human_source_col, model_source_col,
            classes=None, sheet_name="", output_xlsx=None,
            match_mode="classes", target_key="施工占道"):
    """将标签文本转为布尔值。

    Args:
        xlsx_path: Excel 文件路径
        human_source_col: 人工标注源列（列号int / 列名str / 列字母str）
        model_source_col: 模型预测源列
        classes: 正例类别集合，默认使用模块级 CLASSES
        sheet_name: 工作表名称，空字符串自动选择
        output_xlsx: 输出路径，None 则覆盖原文件
        match_mode: "classes" 关键词匹配，"dict" 字典解析
        target_key: dict 模式下的目标键（默认 "施工占道"）

    Returns:
        int: 写入的单元格数
    """
    if classes is not None:
        match_classes = set(classes)
    else:
        match_classes = CLASSES

    def _is_match_classes(value):
        if not isinstance(value, str):
            return False
        text = value.strip()
        return any(cls in text for cls in match_classes)

    def _is_match_dict(value):
        result = _parse_dict_result(value, target_key)
        return bool(result) if result is not None else False

    # 选择匹配函数
    if match_mode == "dict":
        _is_match = _is_match_dict
    else:
        _is_match = _is_match_classes

    src_path = Path(xlsx_path)
    if output_xlsx and str(output_xlsx) != str(xlsx_path):
        shutil.copy2(src_path, output_xlsx)
        src_path = Path(output_xlsx)

    wb = openpyxl.load_workbook(src_path)

    if sheet_name and sheet_name in wb.sheetnames:
        sheets = [wb[sheet_name]]
    else:
        sheets = [wb[n] for n in wb.sheetnames]

    total_written = 0
    for ws in sheets:
        human_col = _resolve_col(ws, human_source_col)
        model_col = _resolve_col(ws, model_source_col)
        if not human_col or not model_col:
            continue
        human_tgt_col = human_col + 1
        model_tgt_col = model_col + 1

        # 先在目标列写入表头
        human_src_header = ws.cell(row=1, column=human_col).value or ""
        model_src_header = ws.cell(row=1, column=model_col).value or ""
        if human_src_header:
            ws.cell(row=1, column=human_tgt_col, value=f"{human_src_header}_bool")
        if model_src_header:
            ws.cell(row=1, column=model_tgt_col, value="模型推理_bool")

        for r in range(2, ws.max_row + 1):
            ws.cell(row=r, column=human_tgt_col, value=None)
            ws.cell(row=r, column=model_tgt_col, value=None)
        for r in range(2, ws.max_row + 1):
            human_val = ws.cell(row=r, column=human_col).value
            model_val = ws.cell(row=r, column=model_col).value
            has_human = human_val is not None and str(human_val).strip() != ""
            if has_human:
                ws.cell(row=r, column=human_tgt_col, value=bool(_is_match(human_val)))
                total_written += 1
                if model_val is not None and str(model_val).strip() != "":
                    ws.cell(row=r, column=model_tgt_col, value=bool(_is_match(model_val)))
                    total_written += 1

    try:
        wb.save(src_path)
        print(f"done {','.join(ws.title for ws in sheets)} {total_written}")
    except PermissionError:
        print(f"permission_denied_close_file {','.join(ws.title for ws in sheets)}")

    return total_written

def main():
    parser = argparse.ArgumentParser(description="Convert labels to boolean based on CLASSES or dict parsing.")
    parser.add_argument("--xlsx", default=str(XLSX_PATH), help="Excel file path")
    parser.add_argument("--human-col", default=HUMAN_SOURCE_COL_LETTER,
                        help="Human label source column (letter or header name)")
    parser.add_argument("--model-col", default=MODEL_SOURCE_COL_LETTER,
                        help="Model prediction source column (letter or header name)")
    parser.add_argument("--sheet", default=SHEET_NAME, help="Sheet name")
    parser.add_argument("--output", default=None, help="Output xlsx path")
    parser.add_argument("--match-mode", choices=["classes", "dict"], default="classes",
                        help="Matching mode: 'classes' for keyword matching, 'dict' for JSON/dict parsing")
    parser.add_argument("--target-key", default="施工占道",
                        help="Target key for dict mode (default: 施工占道)")
    args = parser.parse_args()

    convert(
        xlsx_path=args.xlsx,
        human_source_col=args.human_col,
        model_source_col=args.model_col,
        sheet_name=args.sheet,
        output_xlsx=args.output,
        match_mode=args.match_mode,
        target_key=args.target_key,
    )

if __name__ == "__main__":
    main()
