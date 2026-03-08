from pathlib import Path
import openpyxl

XLSX_PATH = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\云端与板端结果对比.xlsx")
SHEET_NAME = ""
C_COL_LETTER = "C"
D_COL_LETTER = "D"
E_COL_LETTER = "E"
F_COL_LETTER = "F"
G_COL_LETTER = "G"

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

def normalize_cell(value):
    if value is None:
        return None
    text = str(value).strip()
    return text if text != "" else None

def main():
    wb = openpyxl.load_workbook(XLSX_PATH)
    c_col = col_letter_to_index(C_COL_LETTER)
    d_col = col_letter_to_index(D_COL_LETTER)
    e_col = col_letter_to_index(E_COL_LETTER)
    f_col = col_letter_to_index(F_COL_LETTER)
    g_col = col_letter_to_index(G_COL_LETTER)
    if not c_col or not d_col or not e_col or not f_col or not g_col:
        raise RuntimeError("Invalid column letter")
    sheets = pick_sheets(wb)
    total_written = 0
    for ws in sheets:
        for r in range(2, ws.max_row + 1):
            c_val = normalize_cell(ws.cell(row=r, column=c_col).value)
            d_val = normalize_cell(ws.cell(row=r, column=d_col).value)
            f_val = normalize_cell(ws.cell(row=r, column=f_col).value)
            if c_val is None or d_val is None:
                ws.cell(row=r, column=e_col, value=None)
            else:
                ws.cell(row=r, column=e_col, value=bool(c_val == d_val))
                total_written += 1
            if c_val is None or f_val is None:
                ws.cell(row=r, column=g_col, value=None)
            else:
                ws.cell(row=r, column=g_col, value=bool(c_val == f_val))
                total_written += 1
    try:
        wb.save(XLSX_PATH)
        print("done", ",".join(ws.title for ws in sheets), total_written)
    except PermissionError:
        print("permission_denied_close_file", ",".join(ws.title for ws in sheets))

if __name__ == "__main__":
    main()
