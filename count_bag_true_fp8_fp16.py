from pathlib import Path
import openpyxl

XLSX_PATH = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\FP8与FP16结果对比.xlsx")
SHEET1_NAME = ""
SHEET2_NAME = ""
OUTPUT_SHEET_NAME = "sheet3"
DEFAULT_BAG_COL_LETTER = "A"
DEFAULT_FP8_COL_LETTER = "F"
DEFAULT_FP16_COL_LETTER = "G"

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

def normalize_header(v):
    if v is None:
        return ""
    return str(v).strip().lower()

def find_col_by_header(headers, keywords):
    keys = [k.lower() for k in keywords]
    for idx, h in enumerate(headers, 1):
        if not h:
            continue
        for k in keys:
            if k and k in h:
                return idx
    return None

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
        if t in {"true", "yes", "y", "1", "是"}:
            return True
        if t in {"false", "no", "n", "0", "否"}:
            return False
    return None

def pick_sheet_by_hint(wb, hint):
    if hint and hint in wb.sheetnames:
        return wb[hint]
    return None

def pick_sheet_by_keywords(wb, keywords):
    for name in wb.sheetnames:
        if any(k in name for k in keywords):
            return wb[name]
    return None

def detect_columns(ws):
    max_col = ws.max_column
    headers = [normalize_header(ws.cell(row=1, column=c).value) for c in range(1, max_col + 1)]

    bag_col = find_col_by_header(headers, ["bag_name", "bagname", "bag", "bag名", "bag名称"]) or col_letter_to_index(DEFAULT_BAG_COL_LETTER)

    fp8_col = find_col_by_header(headers, ["fp8", "fp8结果", "fp8模型", "fp8推理", "fp8_bool", "fp8是否"])
    fp16_col = find_col_by_header(headers, ["fp16", "fp16结果", "fp16模型", "fp16推理", "fp16_bool", "fp16是否"])

    if fp8_col is None:
        fp8_col = col_letter_to_index(DEFAULT_FP8_COL_LETTER)
    if fp16_col is None:
        fp16_col = col_letter_to_index(DEFAULT_FP16_COL_LETTER)

    return bag_col, fp8_col, fp16_col

def count_true_per_bag(ws, bag_col, fp8_col, fp16_col):
    counts = {}
    for r in range(2, ws.max_row + 1):
        bag = ws.cell(row=r, column=bag_col).value if bag_col else None
        if bag is None or str(bag).strip() == "":
            continue
        key = str(bag).strip()
        fp8_val = ws.cell(row=r, column=fp8_col).value if fp8_col else None
        fp16_val = ws.cell(row=r, column=fp16_col).value if fp16_col else None
        fp8_is = parse_bool(fp8_val)
        fp16_is = parse_bool(fp16_val)
        if key not in counts:
            counts[key] = [0, 0]
        if fp8_is is True:
            counts[key][0] += 1
        if fp16_is is True:
            counts[key][1] += 1
    return counts

def ensure_header(ws, header):
    for c in range(1, ws.max_column + 1):
        v = ws.cell(row=1, column=c).value
        if v == header:
            return c
    col = ws.max_column + 1
    ws.cell(row=1, column=col, value=header)
    return col

def main():
    wb = openpyxl.load_workbook(XLSX_PATH)

    ws1 = pick_sheet_by_hint(wb, SHEET1_NAME)
    ws2 = pick_sheet_by_hint(wb, SHEET2_NAME)
    if ws1 is None:
        ws1 = pick_sheet_by_keywords(wb, ["如冰"])
    if ws2 is None:
        ws2 = pick_sheet_by_keywords(wb, ["雪丽"])
    if ws1 is None or ws2 is None:
        sheets = wb.sheetnames
        ws1 = wb[sheets[0]]
        ws2 = wb[sheets[1]] if len(sheets) > 1 else wb[sheets[0]]

    bag_col1, fp8_col1, fp16_col1 = detect_columns(ws1)
    bag_col2, fp8_col2, fp16_col2 = detect_columns(ws2)

    counts1 = count_true_per_bag(ws1, bag_col1, fp8_col1, fp16_col1)
    counts2 = count_true_per_bag(ws2, bag_col2, fp8_col2, fp16_col2)

    if OUTPUT_SHEET_NAME in wb.sheetnames:
        ws_out = wb[OUTPUT_SHEET_NAME]
    else:
        ws_out = wb.create_sheet(OUTPUT_SHEET_NAME)

    header_bag = "bag_name"
    h1 = ws1.title
    h2 = ws2.title
    col_bag = ensure_header(ws_out, header_bag)
    col_1_fp8 = ensure_header(ws_out, f"{h1}_fp8_true")
    col_1_fp16 = ensure_header(ws_out, f"{h1}_fp16_true")
    col_2_fp8 = ensure_header(ws_out, f"{h2}_fp8_true")
    col_2_fp16 = ensure_header(ws_out, f"{h2}_fp16_true")

    existing_rows = {}
    for r in range(2, ws_out.max_row + 1):
        bag = ws_out.cell(row=r, column=col_bag).value
        if bag is None or str(bag).strip() == "":
            continue
        existing_rows[str(bag).strip()] = r

    all_bags = set()
    all_bags.update(counts1.keys())
    all_bags.update(counts2.keys())
    all_bags.update(existing_rows.keys())

    for bag in sorted(all_bags):
        if bag in existing_rows:
            r = existing_rows[bag]
        else:
            r = ws_out.max_row + 1
            ws_out.cell(row=r, column=col_bag, value=bag)
            existing_rows[bag] = r
        c1 = counts1.get(bag, [0, 0])
        c2 = counts2.get(bag, [0, 0])
        ws_out.cell(row=r, column=col_1_fp8, value=int(c1[0]))
        ws_out.cell(row=r, column=col_1_fp16, value=int(c1[1]))
        ws_out.cell(row=r, column=col_2_fp8, value=int(c2[0]))
        ws_out.cell(row=r, column=col_2_fp16, value=int(c2[1]))

    wb.save(XLSX_PATH)
    print("done", ws1.title, ws2.title, OUTPUT_SHEET_NAME, len(all_bags))

if __name__ == "__main__":
    main()
