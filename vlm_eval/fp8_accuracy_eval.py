import re
from pathlib import Path
import openpyxl

XLSX_PATH = Path("/Users/ahs/Downloads/qwen3板端推理结果对比_20260127 (1).xlsx")
SHEET_NAME = "测试结果"
MODE = "same_construction_status"
CONSTRUCTION_CLASSES = {"施工占道","交通管制","锥桶占道","水马占道","锥桶水马占道"}
HUMAN_COL_LETTER = "C"
MODEL_COL_LETTER = "F"
OUTPUT_COL_LETTER = "I"

def ensure_sheet(wb, name):
    if name in wb.sheetnames:
        return wb[name]
    return wb.active

def headers(ws):
    return [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]

def find_or_add_header(ws, name):
    hs = headers(ws)
    try:
        return hs.index(name) + 1
    except ValueError:
        ws.cell(row=1, column=ws.max_column + 1, value=name)
        return ws.max_column

def parse_fp8_transport(s):
    if not isinstance(s, str):
        return None
    t = s.strip()
    if t.startswith("```") and t.endswith("```"):
        t = t[3:-3].strip()
    if t.startswith("yaml"):
        t = t[len("yaml"):].lstrip()
    t = t.replace("\r", " ").replace("\n", " ")
    m = re.search(r"交通\s*[:：]\s*([^\s]+?)\s*天气", t)
    return m.group(1) if m else (t if t else None)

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

def pick_col(ws, letter, header_name):
    idx = col_letter_to_index(letter)
    if idx:
        return idx
    hs = headers(ws)
    if header_name in hs:
        return hs.index(header_name) + 1
    return None

def evaluate(ws):
    human_col = pick_col(ws, HUMAN_COL_LETTER, "人工标注结果")
    fp8_col = pick_col(ws, MODEL_COL_LETTER, "推理设置2：vit_fp16 + llm fp8")
    acc_col = pick_col(ws, OUTPUT_COL_LETTER, "fp8精确值") or find_or_add_header(ws, "fp8精确值")
    if not human_col or not fp8_col:
        raise RuntimeError("Missing compare columns")
    ws.cell(row=1, column=acc_col, value="fp8精确值")
    true_count = 0
    false_count = 0
    skip_count = 0
    for r in range(2, ws.max_row + 1):
        human = ws.cell(row=r, column=human_col).value
        fp8 = ws.cell(row=r, column=fp8_col).value
        if human is None or fp8 is None:
            ws.cell(row=r, column=acc_col, value=None)
            skip_count += 1
            continue
        fp8_val = parse_fp8_transport(fp8)
        if fp8_val is None:
            ws.cell(row=r, column=acc_col, value=None)
            skip_count += 1
            continue
        human_is = str(human).strip() in CONSTRUCTION_CLASSES
        fp8_is = str(fp8_val).strip() in CONSTRUCTION_CLASSES
        if MODE == "both_non_construction_true":
            val = (not human_is) and (not fp8_is)
        else:
            val = human_is == fp8_is
        ws.cell(row=r, column=acc_col, value=bool(val))
        if val:
            true_count += 1
        else:
            false_count += 1
    return true_count, false_count, skip_count

def main():
    wb = openpyxl.load_workbook(XLSX_PATH)
    ws = ensure_sheet(wb, SHEET_NAME)
    t, f, s = evaluate(ws)
    wb.save(XLSX_PATH)
    print("true", t, "false", f, "skip", s)

if __name__ == "__main__":
    main()
