from pathlib import Path
import openpyxl

REF_XLSX = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\result_fp8_0123.xlsx")
TARGET_XLSX = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\result_fp16_0123.xlsx")
SHEET_NAME = ""
KEY_COLUMNS = ("bag_name", "image_name")

def pick_sheet(wb):
    if SHEET_NAME and SHEET_NAME in wb.sheetnames:
        return wb[SHEET_NAME]
    return wb[wb.sheetnames[0]]

def detect_header_row(rows, key_cols):
    best_idx = 0
    best_hits = -1
    key_set = set(k.lower() for k in key_cols)
    for i, row in enumerate(rows[:10]):
        hits = 0
        for cell in row:
            name = str(cell).strip().lower()
            if name in key_set:
                hits += 1
        if hits > best_hits:
            best_hits = hits
            best_idx = i
    return best_idx

def get_col_indexes(headers, key_cols):
    idx = []
    lower = [str(h).strip().lower() for h in headers]
    for k in key_cols:
        k = k.strip().lower()
        if k in lower:
            idx.append(lower.index(k))
        else:
            idx.append(None)
    return idx

def build_key(row, idxs):
    parts = []
    for i in idxs:
        if i is None or i >= len(row):
            parts.append("")
        else:
            v = row[i]
            parts.append("" if v is None else str(v))
    return tuple(parts)

def main():
    wb_ref = openpyxl.load_workbook(REF_XLSX)
    wb_tgt = openpyxl.load_workbook(TARGET_XLSX)
    ws_ref = pick_sheet(wb_ref)
    ws_tgt = pick_sheet(wb_tgt)

    rows_ref = list(ws_ref.iter_rows(values_only=True))
    rows_tgt = list(ws_tgt.iter_rows(values_only=True))
    if not rows_ref or not rows_tgt:
        raise RuntimeError("empty sheet")

    header_idx_ref = detect_header_row(rows_ref, KEY_COLUMNS)
    header_idx_tgt = detect_header_row(rows_tgt, KEY_COLUMNS)
    headers_ref = list(rows_ref[header_idx_ref])
    headers_tgt = list(rows_tgt[header_idx_tgt])
    data_ref = rows_ref[header_idx_ref + 1 :]
    data_tgt = rows_tgt[header_idx_tgt + 1 :]

    idxs_ref = get_col_indexes(headers_ref, KEY_COLUMNS)
    idxs_tgt = get_col_indexes(headers_tgt, KEY_COLUMNS)
    if any(i is None for i in idxs_ref) or any(i is None for i in idxs_tgt):
        raise RuntimeError("missing key columns")

    ref_order = [build_key(row, idxs_ref) for row in data_ref]

    tgt_map = {}
    for row in data_tgt:
        key = build_key(row, idxs_tgt)
        tgt_map.setdefault(key, []).append(row)

    reordered = []
    matched = 0
    for key in ref_order:
        if key in tgt_map and tgt_map[key]:
            reordered.append(tgt_map[key].pop(0))
            matched += 1

    remaining = []
    for rows in tgt_map.values():
        remaining.extend(rows)

    ws_tgt.delete_rows(1, ws_tgt.max_row)
    ws_tgt.append(headers_tgt)
    for row in reordered:
        ws_tgt.append(row)
    for row in remaining:
        ws_tgt.append(row)

    wb_tgt.save(TARGET_XLSX)
    print("matched", matched)
    print("total_ref", len(ref_order))
    print("total_tgt", len(data_tgt))
    print("remaining", len(remaining))
    print("sheet_ref", ws_ref.title)
    print("sheet_tgt", ws_tgt.title)

if __name__ == "__main__":
    main()
