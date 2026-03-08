from pathlib import Path
import argparse
import openpyxl

XLSX_PATH = Path(r"C:\Users\13454\Downloads\施工负样本_xl_20260225-1(去换行符)_fp8推理结果统计.xlsx")
SHEET_NAME = ""
HUMAN_COL_LETTER = "D"
MODEL_COL_LETTER = "F"

def ensure_sheet(wb, name):
    if name in wb.sheetnames:
        return wb[name]
    return wb.active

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

def parse_bool(s):
    if s is True:
        return True
    if s is False:
        return False
    if s is None:
        return None
    if isinstance(s, (int, float)):
        if s == 1:
            return True
        if s == 0:
            return False
    if isinstance(s, str):
        t = s.strip().lower()
        if t in {"true", "yes", "y", "1"}:
            return True
        if t in {"false", "no", "n", "0"}:
            return False
    return None

def is_positive_human(v):
    return parse_bool(v)

def is_positive_model(v):
    return parse_bool(v)

def pick_best_sheet(wb, human_col, model_col):
    best_ws = None
    best_count = -1
    for name in wb.sheetnames:
        ws = wb[name]
        count = 0
        for r in range(2, ws.max_row + 1):
            hv = ws.cell(row=r, column=human_col).value
            mv = ws.cell(row=r, column=model_col).value
            if hv is not None and str(hv).strip() != "" and mv is not None and str(mv).strip() != "":
                count += 1
        if count > best_count:
            best_count = count
            best_ws = ws
    return best_ws, best_count

def _resolve_col(ws, col_spec):
    """将列号(int)、列名(str) 或列字母转为整数列号(1-based)。"""
    if isinstance(col_spec, int):
        return col_spec
    if isinstance(col_spec, str):
        col_spec = col_spec.strip()
        idx = col_letter_to_index(col_spec)
        if idx is not None and len(col_spec) <= 3 and col_spec.isalpha():
            return idx
        for c in range(1, ws.max_column + 1):
            hv = ws.cell(row=1, column=c).value
            if hv is not None and str(hv).strip() == col_spec:
                return c
        for c in range(1, ws.max_column + 1):
            hv = ws.cell(row=1, column=c).value
            if hv is not None and col_spec in str(hv).strip():
                return c
    return None


def evaluate(xlsx_path, human_col, model_col, sheet_name=""):
    """计算评测指标。

    Args:
        xlsx_path: Excel 文件路径
        human_col: 人工标注列（列号int / 列名str / 列字母str）
        model_col: 模型预测列
        sheet_name: 工作表名称，空字符串自动选择

    Returns:
        dict: 包含 tp, fp, tn, fn, skip 和各项百分比指标
    """
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)

    ws = None
    if sheet_name and sheet_name in wb.sheetnames:
        ws = wb[sheet_name]

    if ws is not None:
        h_col = _resolve_col(ws, human_col)
        m_col = _resolve_col(ws, model_col)
    else:
        # 尝试在所有 sheet 中找到最佳的
        h_col = m_col = None
        for name in wb.sheetnames:
            candidate = wb[name]
            hc = _resolve_col(candidate, human_col)
            mc = _resolve_col(candidate, model_col)
            if hc and mc:
                ws = candidate
                h_col = hc
                m_col = mc
                break
        if ws is None:
            ws = wb[wb.sheetnames[0]]
            h_col = _resolve_col(ws, human_col)
            m_col = _resolve_col(ws, model_col)

    if not h_col or not m_col:
        # 回退到 pick_best_sheet
        if isinstance(human_col, int) and isinstance(model_col, int):
            ws, _ = pick_best_sheet(wb, human_col, model_col)
            h_col = human_col
            m_col = model_col
        else:
            raise RuntimeError(
                f"无法定位列: human_col={human_col}, model_col={model_col}"
            )

    tp = fp = tn = fn = 0
    skip = 0
    for r in range(2, ws.max_row + 1):
        human = ws.cell(row=r, column=h_col).value
        model = ws.cell(row=r, column=m_col).value
        if human is None or str(human).strip() == "" or model is None or str(model).strip() == "":
            skip += 1
            continue
        human_is = is_positive_human(human)
        model_is = is_positive_model(model)
        if human_is and model_is:
            tp += 1
        elif human_is and not model_is:
            fn += 1
        elif not human_is and model_is:
            fp += 1
        else:
            tn += 1

    total = tp + fp + tn + fn
    acc = (tp + tn) / total if total else 0.0
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    fnr = fn / (tp + fn) if (tp + fn) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0

    result = {
        "sheet": ws.title,
        "tp": tp, "fp": fp, "tn": tn, "fn": fn, "skip": skip,
        "准确率(Accuracy)": round(acc * 100, 4),
        "精确率(Precision)": round(prec * 100, 4),
        "召回率(Recall)": round(rec * 100, 4),
        "误检率(FPR/误报率)": round(fpr * 100, 4),
        "漏检率(FNR/漏报率)": round(fnr * 100, 4),
    }
    return result


def main():
    parser = argparse.ArgumentParser(description="Compute evaluation metrics from Excel.")
    parser.add_argument("--xlsx", default=str(XLSX_PATH), help="Excel file path")
    parser.add_argument("--human-col", default=HUMAN_COL_LETTER,
                        help="Human label column (letter or header name)")
    parser.add_argument("--model-col", default=MODEL_COL_LETTER,
                        help="Model prediction column (letter or header name)")
    parser.add_argument("--sheet", default=SHEET_NAME, help="Sheet name")
    args = parser.parse_args()

    result = evaluate(
        xlsx_path=args.xlsx,
        human_col=args.human_col,
        model_col=args.model_col,
        sheet_name=args.sheet,
    )

    print("sheet", result["sheet"])
    print("tp", result["tp"], "fp", result["fp"], "tn", result["tn"],
          "fn", result["fn"], "skip", result["skip"])
    for key in ["准确率(Accuracy)", "精确率(Precision)", "召回率(Recall)",
                "误检率(FPR/误报率)", "漏检率(FNR/漏报率)"]:
        print(key, result[key])

if __name__ == "__main__":
    main()
