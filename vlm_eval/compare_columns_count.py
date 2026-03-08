from pathlib import Path
import argparse
import openpyxl

XLSX_PATH = Path(r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\板端_云端推理结果对比.xlsx")
SHEET_NAME = "sheet3"
PAIRS = [("C", "F"), ("D", "G")]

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

def pick_sheet(wb, name):
    if name and name in wb.sheetnames:
        return wb[name]
    return wb[wb.sheetnames[0]]

def normalize_cell(value):
    if value is None:
        return None
    text = str(value).strip()
    return text if text != "" else None

def main():
    parser = argparse.ArgumentParser(description="Compare two column pairs and write results.")
    parser.add_argument("--xlsx", default=str(XLSX_PATH), help="xlsx path")
    parser.add_argument("--sheet", default=SHEET_NAME, help="sheet name")
    args = parser.parse_args()

    wb = openpyxl.load_workbook(Path(args.xlsx))
    ws = pick_sheet(wb, args.sheet)
    pairs = [(col_letter_to_index(a), col_letter_to_index(b), a, b) for a, b in PAIRS]
    if any(a is None or b is None for a, b, _, _ in pairs):
        raise RuntimeError("Invalid column letter")

    insert_at = ws.max_column + 1
    headers = [f"{a_l}_vs_{b_l}" for _, _, a_l, b_l in pairs]
    for i, h in enumerate(headers):
        ws.cell(row=1, column=insert_at + i, value=h)

    counts = []
    for idx, (a_idx, b_idx, a_l, b_l) in enumerate(pairs):
        match = 0
        mismatch = 0
        skip = 0
        for r in range(2, ws.max_row + 1):
            a_val = normalize_cell(ws.cell(row=r, column=a_idx).value)
            b_val = normalize_cell(ws.cell(row=r, column=b_idx).value)
            if a_val is None or b_val is None:
                ws.cell(row=r, column=insert_at + idx, value=None)
                skip += 1
                continue
            same = bool(a_val == b_val)
            ws.cell(row=r, column=insert_at + idx, value=same)
            if same:
                match += 1
            else:
                mismatch += 1
        counts.append((a_l, b_l, match, mismatch, skip))

    wb.save(Path(args.xlsx))
    print("sheet", ws.title)
    for a_l, b_l, match, mismatch, skip in counts:
        print(f"pair {a_l}-{b_l} match {match} mismatch {mismatch} skip {skip}")

if __name__ == "__main__":
    main()
