from pathlib import Path
import re
import openpyxl

XLSX_PATH = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\result_fp8_lrb_0227.xlsx")
SHEET_NAME = "如冰提示词_板端fp8与fp16结果对比"
MODEL_SOURCE_COL_LETTER = "E"
HUMAN_SOURCE_COL_LETTER = "C"
HUMAN_FALLBACK_COL_LETTER = "D"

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

def parse_model_dict(value):
    if value is None:
        return None
    text = str(value)
    m = re.search(r"(?:['\"])?施工占道(?:['\"])?\s*[:：]\s*(?:['\"])?(是|否)(?:['\"])?", text)
    if not m:
        m2 = re.search(r"(?:['\"])?交通(?:['\"])?\s*[:：]\s*(?:['\"])?([^\n\r`，。,;；]+)", text)
        if not m2:
            return None
        traffic = m2.group(1).strip()
        if "施工占道" in traffic:
            return True
        if traffic:
            return False
        return None
    return m.group(1) == "是"

def main():
    wb = openpyxl.load_workbook(XLSX_PATH)
    model_src_col = col_letter_to_index(MODEL_SOURCE_COL_LETTER)
    human_src_col = col_letter_to_index(HUMAN_SOURCE_COL_LETTER)
    human_fallback_col = col_letter_to_index(HUMAN_FALLBACK_COL_LETTER)
    if not model_src_col or not human_src_col:
        raise RuntimeError("Invalid column letter")
    model_tgt_col = model_src_col + 1
    sheets = pick_sheets(wb)
    total_written = 0
    for ws in sheets:
        for r in range(2, ws.max_row + 1):
            ws.cell(row=r, column=model_tgt_col, value=None)
        for r in range(2, ws.max_row + 1):
            human_val = ws.cell(row=r, column=human_src_col).value
            has_human = human_val is not None and str(human_val).strip() != ""
            if not has_human and human_fallback_col:
                hv2 = ws.cell(row=r, column=human_fallback_col).value
                has_human = hv2 is not None and str(hv2).strip() != ""
            if not has_human:
                continue
            model_val = ws.cell(row=r, column=model_src_col).value
            parsed = parse_model_dict(model_val)
            if parsed is not None:
                ws.cell(row=r, column=model_tgt_col, value=bool(parsed))
                total_written += 1
    try:
        wb.save(XLSX_PATH)
        print("done", ",".join(ws.title for ws in sheets), total_written)
    except PermissionError:
        print("permission_denied_close_file", ",".join(ws.title for ws in sheets))

if __name__ == "__main__":
    main()
