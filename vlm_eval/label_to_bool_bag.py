import re
from pathlib import Path
import openpyxl

XLSX_PATH = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\result_fp16_xl_0228_spec.xlsx")
SHEET_NAME = ""
BAG_COL_LETTER = "A"
IMAGE_COL_LETTER = "B"
MODEL_SOURCE_COL_LETTER = "E"
CLASSES = {"施工占道", "交通管制", "锥桶占道", "水马占道", "锥桶水马占道"}
NEW_COL_HEADER = "模型推理_每10帧"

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

def pick_sheets(wb):
    if SHEET_NAME and SHEET_NAME in wb.sheetnames:
        return [wb[SHEET_NAME]]
    return [wb[name] for name in wb.sheetnames]

def is_match(value):
    if not isinstance(value, str):
        return False
    text = value.strip()
    return any(cls in text for cls in CLASSES)

def parse_timestamp(value):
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
    bag_col = col_letter_to_index(BAG_COL_LETTER)
    image_col = col_letter_to_index(IMAGE_COL_LETTER)
    model_src_col = col_letter_to_index(MODEL_SOURCE_COL_LETTER)
    if not bag_col or not image_col or not model_src_col:
        raise RuntimeError("Invalid column letter")

    sheets = pick_sheets(wb)
    total_written = 0
    for ws in sheets:
        new_col = ensure_header(ws, NEW_COL_HEADER)
        rows_by_bag = {}
        for r in range(2, ws.max_row + 1):
            bag_val = ws.cell(row=r, column=bag_col).value
            img_val = ws.cell(row=r, column=image_col).value
            ts = parse_timestamp(img_val)
            if ts is None or bag_val is None or str(bag_val).strip() == "":
                ws.cell(row=r, column=new_col, value=None)
                continue
            key = str(bag_val)
            rows_by_bag.setdefault(key, []).append((ts, r))

        selected_rows = set()
        for bag_key, items in rows_by_bag.items():
            items.sort(key=lambda x: x[0])
            for idx, (_, r) in enumerate(items):
                if idx % 10 == 0:
                    selected_rows.add(r)

        for r in range(2, ws.max_row + 1):
            if r not in selected_rows:
                ws.cell(row=r, column=new_col, value=None)
                continue
            model_val = ws.cell(row=r, column=model_src_col).value
            result = False
            if model_val is not None and str(model_val).strip() != "":
                result = bool(is_match(model_val))
            ws.cell(row=r, column=new_col, value=result)
            total_written += 1
    try:
        wb.save(XLSX_PATH)
        print("done", ",".join(ws.title for ws in sheets), total_written)
    except PermissionError:
        print("permission_denied_close_file", ",".join(ws.title for ws in sheets))

if __name__ == "__main__":
    main()
