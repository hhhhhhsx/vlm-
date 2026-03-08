from pathlib import Path
import argparse
import re
import openpyxl

XLSX_PATH = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\result_fp16_xl_0228_spec.xlsx")
SHEET_NAME = ""
BAG_COL = "A"
MODEL_COL = "E"
OUTPUT_SHEET = "bag_true_false_stats"
MATCH_MODE = "classes"
TARGET_KEY = "施工占道"
CLASSES = {"施工占道", "交通管制", "锥桶占道", "水马占道", "锥桶水马占道"}
OUTPUT_BOOL_COL_LETTER = "H"
OUTPUT_BOOL_HEADER = "模型推理_all_bool"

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

def _resolve_col(ws, col_spec):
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

def _parse_dict_result(value, target_key):
    if value is None:
        return None
    text = str(value)
    pattern = rf"(?:['\"])?{re.escape(target_key)}(?:['\"])?\s*[:：]\s*(?:['\"])?(是|否)(?:['\"])?"
    m = re.search(pattern, text)
    if m:
        return m.group(1) == "是"
    m2 = re.search(r"(?:['\"])?交通(?:['\"])?\s*[:：]\s*(?:['\"])?([^\n\r`，。,;；]+)", text)
    if m2:
        traffic = m2.group(1).strip()
        if "施工占道" in traffic:
            return True
        if traffic:
            return False
    return None

def _is_match(value, mode, target_key):
    if mode == "dict":
        result = _parse_dict_result(value, target_key)
        return bool(result) if result is not None else False
    if not isinstance(value, str):
        return False
    text = value.strip()
    return any(cls in text for cls in CLASSES)

def main():
    parser = argparse.ArgumentParser(description="Count true/false per bag and compute ratios.")
    parser.add_argument("--xlsx", default=str(XLSX_PATH))
    parser.add_argument("--sheet", default=SHEET_NAME)
    parser.add_argument("--bag-col", default=BAG_COL)
    parser.add_argument("--model-col", default=MODEL_COL)
    parser.add_argument("--output-sheet", default=OUTPUT_SHEET)
    parser.add_argument("--output-bool-col", default=OUTPUT_BOOL_COL_LETTER)
    parser.add_argument("--output-bool-header", default=OUTPUT_BOOL_HEADER)
    parser.add_argument("--match-mode", choices=["classes", "dict"], default=MATCH_MODE)
    parser.add_argument("--target-key", default=TARGET_KEY)
    args = parser.parse_args()

    wb = openpyxl.load_workbook(args.xlsx)
    if args.sheet and args.sheet in wb.sheetnames:
        ws = wb[args.sheet]
    else:
        ws = wb[wb.sheetnames[0]]

    bag_col = _resolve_col(ws, args.bag_col)
    model_col = _resolve_col(ws, args.model_col)
    out_bool_col = _resolve_col(ws, args.output_bool_col)
    if not bag_col or not model_col:
        raise RuntimeError("Missing bag/model columns")
    if not out_bool_col:
        raise RuntimeError("Missing output bool column")

    ws.cell(row=1, column=out_bool_col, value=args.output_bool_header)

    stats = {}
    for r in range(2, ws.max_row + 1):
        bag = ws.cell(row=r, column=bag_col).value
        if bag is None or str(bag).strip() == "":
            continue
        model_val = ws.cell(row=r, column=model_col).value
        if model_val is None or str(model_val).strip() == "":
            continue
        key = str(bag).strip()
        if key not in stats:
            stats[key] = [0, 0]
        is_true = _is_match(model_val, args.match_mode, args.target_key)
        ws.cell(row=r, column=out_bool_col, value=bool(is_true))
        if is_true:
            stats[key][0] += 1
        else:
            stats[key][1] += 1

    if args.output_sheet in wb.sheetnames:
        ws_out = wb[args.output_sheet]
        ws_out.delete_rows(1, ws_out.max_row)
    else:
        ws_out = wb.create_sheet(args.output_sheet)

    ws_out.append(["bag_name", "true_count", "false_count", "total", "true_percent", "false_percent"])
    for bag in sorted(stats.keys()):
        t, f = stats[bag]
        total = t + f
        t_pct = round((t / total) * 100, 4) if total else 0.0
        f_pct = round((f / total) * 100, 4) if total else 0.0
        ws_out.append([bag, t, f, total, f"{t_pct}%", f"{f_pct}%"])

    wb.save(args.xlsx)
    print("done", ws.title, args.output_sheet, len(stats))

if __name__ == "__main__":
    main()
