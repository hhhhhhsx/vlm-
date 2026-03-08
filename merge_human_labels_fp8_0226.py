from pathlib import Path
import argparse
import openpyxl

TARGET_XLSX = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\result_fp8_0226.xlsx")
SOURCE_XLSX = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\qwen3板端推理结果对比_20260127.xlsx")
TARGET_SHEET = ""
SOURCE_SHEET = ""

def pick_sheet(wb, name):
    if name and name in wb.sheetnames:
        return wb[name]
    return wb[wb.sheetnames[0]]

def find_best_sheet(wb, bag_keys, image_keys):
    best_ws = None
    best_score = -1
    best_header_row = 1
    best_headers = []
    for name in wb.sheetnames:
        ws = wb[name]
        header_row = detect_header_row(ws, bag_keys, image_keys)
        headers = [normalize_header(c.value) for c in ws[header_row]]
        bag_col = find_col(headers, bag_keys)
        image_col = find_col(headers, image_keys)
        human_cols = find_human_cols(headers)
        score = int(bag_col is not None) + int(image_col is not None) + len(human_cols)
        if score > best_score:
            best_score = score
            best_ws = ws
            best_header_row = header_row
            best_headers = headers
    return best_ws, best_header_row, best_headers

def normalize_header(v):
    return str(v).strip() if v is not None else ""

def normalize_key(v):
    return normalize_header(v).replace(" ", "").replace("_", "").lower()

def normalize_value(v):
    if v is None:
        return ""
    return str(v).strip()

def detect_header_row(ws, bag_keys, image_keys):
    best_row = 1
    best_hits = -1
    bag_norm = [normalize_key(k) for k in bag_keys]
    image_norm = [normalize_key(k) for k in image_keys]
    for r in range(1, min(50, ws.max_row) + 1):
        headers = [normalize_header(c.value) for c in ws[r]]
        lower = [normalize_key(h) for h in headers]
        hits = 0
        for k in bag_norm:
            if k in lower:
                hits += 1
        for k in image_norm:
            if k in lower:
                hits += 1
        if hits > best_hits:
            best_hits = hits
            best_row = r
    return best_row

def find_col(headers, candidates):
    lower = [normalize_key(h) for h in headers]
    for c in candidates:
        k = normalize_key(c)
        if k in lower:
            return lower.index(k) + 1
    return None

def find_human_cols(headers):
    out = []
    for idx, h in enumerate(headers, start=1):
        if "人工标注" in h:
            out.append(idx)
    return out

def guess_image_col_by_data(ws, start_row):
    max_col = ws.max_column
    best_col = None
    best_score = -1
    for c in range(1, max_col + 1):
        score = 0
        for r in range(start_row, min(start_row + 200, ws.max_row + 1)):
            v = ws.cell(row=r, column=c).value
            if v is None:
                continue
            s = str(v).lower()
            if ".png" in s or ".jpg" in s or ".jpeg" in s:
                score += 2
            if "camera_forward" in s or "images_resize" in s:
                score += 1
        if score > best_score:
            best_score = score
            best_col = c
    return best_col if best_score > 0 else None

def guess_bag_col_by_data(ws, start_row, image_col):
    max_col = ws.max_column
    best_col = None
    best_score = -1
    for c in range(1, max_col + 1):
        if c == image_col:
            continue
        score = 0
        for r in range(start_row, min(start_row + 200, ws.max_row + 1)):
            v = ws.cell(row=r, column=c).value
            if v is None:
                continue
            s = str(v)
            if "vlm_bag" in s or "Images_resize" in s:
                score += 2
            if "_30_" in s or "_15_" in s or "_5_" in s:
                score += 1
        if score > best_score:
            best_score = score
            best_col = c
    return best_col if best_score > 0 else None

def main():
    parser = argparse.ArgumentParser(description="Merge human labels into target xlsx by bag+image.")
    parser.add_argument("--target", default=str(TARGET_XLSX), help="Target xlsx path")
    parser.add_argument("--source", default=str(SOURCE_XLSX), help="Source xlsx path")
    parser.add_argument("--target-sheet", default=TARGET_SHEET, help="Target sheet name")
    parser.add_argument("--source-sheet", default=SOURCE_SHEET, help="Source sheet name")
    args = parser.parse_args()

    target_path = Path(args.target)
    source_path = Path(args.source)
    wb_t = openpyxl.load_workbook(target_path)
    wb_s = openpyxl.load_workbook(source_path)
    bag_keys = ["bag_name", "bagname", "bag", "bag包", "bag包名", "bag名称"]
    image_keys = ["image_name", "imagename", "image", "图片", "图片名", "图像", "图像名"]

    if args.target_sheet:
        ws_t = pick_sheet(wb_t, args.target_sheet)
        header_row_t = detect_header_row(ws_t, bag_keys, image_keys)
        headers_t = [normalize_header(c.value) for c in ws_t[header_row_t]]
    else:
        ws_t, header_row_t, headers_t = find_best_sheet(wb_t, bag_keys, image_keys)

    if args.source_sheet:
        ws_s = pick_sheet(wb_s, args.source_sheet)
        header_row_s = detect_header_row(ws_s, bag_keys, image_keys)
        headers_s = [normalize_header(c.value) for c in ws_s[header_row_s]]
    else:
        ws_s, header_row_s, headers_s = find_best_sheet(wb_s, bag_keys, image_keys)

    bag_col_t = find_col(headers_t, bag_keys)
    image_col_t = find_col(headers_t, image_keys)
    if not bag_col_t or not image_col_t:
        raise RuntimeError("Target sheet missing bag/image columns")

    bag_col_s = find_col(headers_s, bag_keys)
    image_col_s = find_col(headers_s, image_keys)
    if not bag_col_s or not image_col_s:
        image_col_s = image_col_s or guess_image_col_by_data(ws_s, header_row_s + 1)
        bag_col_s = bag_col_s or guess_bag_col_by_data(ws_s, header_row_s + 1, image_col_s)
    if not bag_col_s or not image_col_s:
        raise RuntimeError("Source sheet missing bag/image columns")

    human_cols_s = find_human_cols(headers_s)
    if not human_cols_s:
        raise RuntimeError("Source sheet missing human label columns")

    pick_cols_s = human_cols_s[:2]
    while len(pick_cols_s) < 2:
        pick_cols_s.append(None)

    insert_at = image_col_t + 1
    ws_t.insert_cols(insert_at, amount=2)

    h1 = headers_s[pick_cols_s[0] - 1] if pick_cols_s[0] else "人工标注"
    h2 = headers_s[pick_cols_s[1] - 1] if pick_cols_s[1] else "人工标注_2"
    ws_t.cell(row=header_row_t, column=insert_at, value=h1)
    ws_t.cell(row=header_row_t, column=insert_at + 1, value=h2)

    mapping = {}
    for r in range(header_row_s + 1, ws_s.max_row + 1):
        bag = normalize_value(ws_s.cell(row=r, column=bag_col_s).value)
        img = normalize_value(ws_s.cell(row=r, column=image_col_s).value)
        if not bag or not img:
            continue
        v1 = normalize_value(ws_s.cell(row=r, column=pick_cols_s[0]).value) if pick_cols_s[0] else ""
        v2 = normalize_value(ws_s.cell(row=r, column=pick_cols_s[1]).value) if pick_cols_s[1] else ""
        mapping[(bag, img)] = (v1, v2)

    matched = 0
    total = 0
    for r in range(header_row_t + 1, ws_t.max_row + 1):
        bag = normalize_value(ws_t.cell(row=r, column=bag_col_t).value)
        img = normalize_value(ws_t.cell(row=r, column=image_col_t).value)
        total += 1
        v1 = v2 = ""
        if bag and img and (bag, img) in mapping:
            v1, v2 = mapping[(bag, img)]
            matched += 1
        ws_t.cell(row=r, column=insert_at, value=v1)
        ws_t.cell(row=r, column=insert_at + 1, value=v2)

    wb_t.save(target_path)
    print("done", ws_t.title, "total", total, "matched", matched)

if __name__ == "__main__":
    main()
