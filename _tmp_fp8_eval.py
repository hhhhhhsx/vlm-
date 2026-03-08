from pathlib import Path
from openpyxl import load_workbook

path = Path(r"c:\Users\13454\Downloads\vlm_eval\vlm_eval\Qwen3_团雾_三次结果对比.xlsx")
wb = load_workbook(path, read_only=True, data_only=True)

def normalize(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return value

def detect_header(row_values):
    return any(isinstance(v, str) and v.strip() for v in row_values)

for sheet in wb.sheetnames:
    ws = wb[sheet]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        continue
    header_row = [normalize(v) for v in rows[0]]
    has_header = detect_header(header_row)
    if has_header:
        headers = header_row
        data_rows = rows[1:]
    else:
        headers = []
        data_rows = rows

    max_cols = max((len(r) for r in rows), default=0)
    if headers and len(headers) < max_cols:
        headers = headers + [""] * (max_cols - len(headers))

    fp8_cols = []
    if headers:
        for idx, h in enumerate(headers):
            if isinstance(h, str) and "fp8" in h.lower():
                fp8_cols.append((idx, h))

    if fp8_cols:
        target_cols = fp8_cols
        mode = "fp8_match"
    else:
        if max_cols >= 3:
            target_cols = [(2, "C")]
            mode = "col_c_fallback"
        else:
            target_cols = []
            mode = "none"

    if not target_cols:
        continue

    cleaned_rows = []
    for r in data_rows:
        r = list(r) + [None] * (max_cols - len(r))
        cleaned_rows.append(r)
    while cleaned_rows and all((normalize(v) == "" for v in cleaned_rows[-1][:3])):
        cleaned_rows.pop()

    for col_idx, col_name in target_cols:
        values = [normalize(r[col_idx]) if col_idx < len(r) else "" for r in cleaned_rows]
        total = len(values)
        hits = sum(1 for v in values if isinstance(v, str) and "团雾" in v)
        false_count = total - hits
        acc = hits / total if total else 0.0
        print("SHEET", sheet)
        print("COLUMN", col_name)
        print("MODE", mode)
        print("TOTAL", total)
        print("TRUE", hits)
        print("FALSE", false_count)
        print("ACCURACY", acc)
        print("---")
