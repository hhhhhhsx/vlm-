#!/usr/bin/env python3
import os
import re
import sys
from dataclasses import dataclass
from typing import Dict, List, Tuple

from docx import Document
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Font
from openpyxl.utils.cell import range_boundaries

ALLOWED_TYPES = ("公交站台", "豁口", "闸机", "商店")

def image_sort_key(image_name: str):
    base = os.path.splitext(image_name)[0]
    try:
        return float(base)
    except Exception:
        return base

def strip_quotes(s: str) -> str:
    s = (s or "").strip()
    if len(s) >= 2 and ((s[0] == s[-1] == '"') or (s[0] == s[-1] == "'")):
        return s[1:-1]
    return s

def normalize_text(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()

def parse_yaml_fields(inferenced_result: str) -> Dict[str, str]:
    if not isinstance(inferenced_result, str):
        return {}
    s = inferenced_result.strip()
    if s.startswith("```") and s.endswith("```"):
        s = s[3:-3].strip()
    if s.startswith("yaml"):
        s = s[len("yaml"):].lstrip()
    out: Dict[str, str] = {}
    for line in s.splitlines():
        m = re.match(r"^\s*([^:#]+?)\s*:\s*(.*?)\s*$", line)
        if not m:
            continue
        k = m.group(1).strip()
        v = strip_quotes(m.group(2).strip())
        if k in ("招牌字样", "类型", "位置", "置信度"):
            out[k] = v
    return out

@dataclass(frozen=True)
class Rule:
    bag: str
    title: str
    expected_type: str
    keywords: Tuple[str, ...]

def expected_type_from_docx(category: str, title: str) -> str:
    c = (category or "").strip()
    t = (title or "").strip()
    if "豁口" in t:
        return "豁口"
    if "闸机" in t:
        return "闸机"
    if "公交" in c or "站台" in c or "公交站" in t or "站台" in t:
        return "公交站台"
    if "餐饮" in c:
        return "商店"
    return "NA"

def keywords_from_title(title: str) -> Tuple[str, ...]:
    t = (title or "").strip()
    keys: List[str] = []
    if "麦当劳" in t:
        keys.extend(["麦当劳", "mcdonald", "mcdonalds", "mcDonald's", "mcd"])
    if "肯德基" in t:
        keys.extend(["肯德基", "kfc"])
    if "星巴克" in t:
        keys.extend(["星巴克", "starbuck", "starbucks", "coffee"])
    if not keys:
        keys.append(t)
    seen = set()
    out: List[str] = []
    for k in keys:
        if k and k not in seen:
            out.append(k)
            seen.add(k)
    return tuple(out)

def extract_rules_from_docx(docx_path: str) -> Dict[str, List[Rule]]:
    doc = Document(docx_path)
    lines = [p.text.strip() for p in doc.paragraphs if (p.text or "").strip()]
    current_category = ""
    by_bag: Dict[str, List[Rule]] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^[一二三四五六七八九十]+、(.+)$", line)
        if m:
            current_category = m.group(1).strip()
            i += 1
            continue
        next_bag = None
        if i + 1 < len(lines):
            next_bag = re.match(r"^(\d{8}-\d{6}_[A-Za-z0-9]+)\.bag$", lines[i + 1])
        if next_bag:
            title = line
            bag = next_bag.group(1)
            et = expected_type_from_docx(current_category, title)
            rule = Rule(bag=bag, title=title, expected_type=et, keywords=keywords_from_title(title))
            by_bag.setdefault(bag, []).append(rule)
            i += 2
            continue
        i += 1
    return by_bag

def is_allowed_type(t: str) -> bool:
    nt = normalize_text(t)
    return any(normalize_text(x) == nt for x in ALLOWED_TYPES)

def type_matches(expected_type: str, actual_type: str) -> bool:
    if expected_type == "NA":
        return False
    et = normalize_text(expected_type)
    at = normalize_text(actual_type)
    return et == at or (et and et in at)

def image_status(fields: Dict[str, str], rules_for_bag: List[Rule]) -> str:
    applicable_rules = [r for r in rules_for_bag if r.expected_type in ALLOWED_TYPES]
    if not applicable_rules:
        return "NA"
    t_raw = fields.get("类型", "")
    sign = normalize_text(fields.get("招牌字样", ""))
    if not (is_allowed_type(t_raw) and sign):
        return "NA"
    saw_type = False
    saw_false = False
    for r in applicable_rules:
        if not type_matches(r.expected_type, t_raw):
            continue
        saw_type = True
        ok_kw = any(normalize_text(k) in sign for k in r.keywords if k)
        if ok_kw:
            return "true"
        saw_false = True
    if saw_false:
        return "false"
    if saw_type:
        return "false"
    return "NA"

def image_status_type_only(fields: Dict[str, str], rules_for_bag: List[Rule]) -> str:
    applicable_rules = [r for r in rules_for_bag if r.expected_type in ALLOWED_TYPES]
    if not applicable_rules:
        return "NA"
    t_raw = fields.get("类型", "")
    if not is_allowed_type(t_raw):
        return "NA"
    if any(type_matches(r.expected_type, t_raw) for r in applicable_rules):
        return "true"
    return "false"

def bag_status(image_statuses: List[str], rules_for_bag: List[Rule]) -> str:
    applicable_rules = [r for r in rules_for_bag if r.expected_type in ALLOWED_TYPES]
    if not applicable_rules:
        return "NA"
    if any(s == "true" for s in image_statuses):
        return "true"
    if any(s == "false" for s in image_statuses):
        return "false"
    return "NA"

def ensure_columns(ws, headers: List[str], new_headers: List[str]) -> Dict[str, int]:
    header_to_col: Dict[str, int] = {}
    for idx, h in enumerate(headers, start=1):
        header_to_col[str(h).strip()] = idx
    max_col = len(headers)
    for nh in new_headers:
        if nh not in header_to_col:
            max_col += 1
            header_to_col[nh] = max_col
            cell = ws.cell(row=1, column=max_col, value=nh)
            cell.font = Font(bold=True)
    return header_to_col

def annotate(docx_path: str, xlsx_path: str):
    rules_by_bag = extract_rules_from_docx(docx_path)

    wb = load_workbook(xlsx_path)
    ws = wb.active
    if "bag层级汇总" in wb.sheetnames:
        wb.remove(wb["bag层级汇总"])
    ws_summary = wb.create_sheet("bag层级汇总")
    ws_summary.append(["bag_name", "bag层级判定"])
    ws_summary["A1"].font = Font(bold=True)
    ws_summary["B1"].font = Font(bold=True)
    if "bag层级汇总_仅类型" in wb.sheetnames:
        wb.remove(wb["bag层级汇总_仅类型"])
    ws_summary_type = wb.create_sheet("bag层级汇总_仅类型")
    ws_summary_type.append(["bag_name", "bag层级判定_仅类型"])
    ws_summary_type["A1"].font = Font(bold=True)
    ws_summary_type["B1"].font = Font(bold=True)

    headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    cols = ensure_columns(ws, headers, ["图片层级判定", "bag层级判定", "图片层级判定_仅类型", "bag层级判定_仅类型"])

    def find_col(*candidates: str):
        for name in candidates:
            if name in cols:
                return cols[name]
        return None

    bag_col = find_col("bag", "bag_name", "bag包", "bag包名")
    img_col = find_col("image_index", "image", "image_name", "图片", "图片名")
    if not bag_col or not img_col:
        raise RuntimeError("Missing required columns: bag/bag_name and image_index/image")

    result_cols: List[int] = []
    for k in ["云端_result", "板端_result", "result", "inferenced_result"]:
        c = cols.get(k)
        if c:
            result_cols.append(c)
    if not result_cols:
        raise RuntimeError("Missing required result columns: 云端_result/板端_result/result")

    bag_eval_col = cols["bag层级判定"]
    bag_eval_type_col = cols["bag层级判定_仅类型"]
    for mr in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(mr))

    current_bag = ""
    for r in range(2, ws.max_row + 1):
        v = ws.cell(row=r, column=bag_col).value
        if v is not None and str(v).strip():
            current_bag = str(v).strip()
        else:
            ws.cell(row=r, column=bag_col, value=current_bag)

    by_bag: Dict[str, List[Tuple[int, str, Dict[str, str]]]] = {}
    for r in range(2, ws.max_row + 1):
        bag = ws.cell(row=r, column=bag_col).value or ""
        img = ws.cell(row=r, column=img_col).value or ""
        res = ""
        for c in result_cols:
            v = ws.cell(row=r, column=c).value
            if v is not None and str(v).strip():
                res = str(v)
                break
        fields = parse_yaml_fields(str(res))
        by_bag.setdefault(str(bag), []).append((r, str(img), fields))

    for bag, items in sorted(by_bag.items(), key=lambda kv: kv[0]):
        rules = rules_by_bag.get(bag, [])
        items.sort(key=lambda x: (image_sort_key(x[1]), x[1]))
        statuses: List[str] = []
        statuses_type: List[str] = []
        row_status: Dict[int, str] = {}
        row_status_type: Dict[int, str] = {}
        for row_idx, _img, fields in items:
            st = image_status(fields, rules)
            statuses.append(st)
            row_status[row_idx] = st
            stt = image_status_type_only(fields, rules)
            statuses_type.append(stt)
            row_status_type[row_idx] = stt
        bst = bag_status(statuses, rules)
        bst_type = bag_status(statuses_type, rules)
        ws_summary.append([bag, bst])
        ws_summary.cell(row=ws_summary.max_row, column=1).alignment = Alignment(vertical="top", wrap_text=True)
        ws_summary.cell(row=ws_summary.max_row, column=2).alignment = Alignment(vertical="top", wrap_text=True)
        ws_summary_type.append([bag, bst_type])
        ws_summary_type.cell(row=ws_summary_type.max_row, column=1).alignment = Alignment(vertical="top", wrap_text=True)
        ws_summary_type.cell(row=ws_summary_type.max_row, column=2).alignment = Alignment(vertical="top", wrap_text=True)

        start_row = min((row_idx for row_idx, _img, _fields in items), default=None)
        end_row = max((row_idx for row_idx, _img, _fields in items), default=None)
        for row_idx, _img, _fields in items:
            ws.cell(row=row_idx, column=cols["图片层级判定"], value=row_status[row_idx])
            ws.cell(row=row_idx, column=cols["图片层级判定_仅类型"], value=row_status_type[row_idx])
            ws.cell(row=row_idx, column=cols["图片层级判定"]).alignment = Alignment(vertical="top", wrap_text=True)
            ws.cell(row=row_idx, column=cols["图片层级判定_仅类型"]).alignment = Alignment(vertical="top", wrap_text=True)
            if row_idx == start_row:
                ws.cell(row=row_idx, column=cols["bag层级判定"], value=bst)
                ws.cell(row=row_idx, column=cols["bag层级判定_仅类型"], value=bst_type)
                ws.cell(row=row_idx, column=cols["bag层级判定"]).alignment = Alignment(vertical="center", wrap_text=True)
                ws.cell(row=row_idx, column=cols["bag层级判定_仅类型"]).alignment = Alignment(vertical="center", wrap_text=True)

        if start_row is not None and end_row is not None and end_row > start_row:
            for r in range(start_row + 1, end_row + 1):
                c1 = ws.cell(row=r, column=bag_col)
                if not isinstance(c1, MergedCell):
                    c1.value = ""
                c2 = ws.cell(row=r, column=bag_eval_col)
                if not isinstance(c2, MergedCell):
                    c2.value = ""
                c3 = ws.cell(row=r, column=bag_eval_type_col)
                if not isinstance(c3, MergedCell):
                    c3.value = ""
            ws.merge_cells(start_row=start_row, start_column=bag_col, end_row=end_row, end_column=bag_col)
            ws.merge_cells(start_row=start_row, start_column=bag_eval_col, end_row=end_row, end_column=bag_eval_col)
            ws.merge_cells(start_row=start_row, start_column=bag_eval_type_col, end_row=end_row, end_column=bag_eval_type_col)
            ws.cell(row=start_row, column=bag_col).alignment = Alignment(vertical="center", wrap_text=True)
            ws.cell(row=start_row, column=bag_eval_col).alignment = Alignment(vertical="center", wrap_text=True)
            ws.cell(row=start_row, column=bag_eval_type_col).alignment = Alignment(vertical="center", wrap_text=True)

    ws_summary.column_dimensions["A"].width = 36
    ws_summary.column_dimensions["B"].width = 12
    ws_summary_type.column_dimensions["A"].width = 36
    ws_summary_type.column_dimensions["B"].width = 18
    wb.save(xlsx_path)

def main():
    if len(sys.argv) < 3:
        print("Usage: python annotate_result_all_xlsx.py <rules.docx> <result_all.xlsx>")
        sys.exit(1)
    annotate(sys.argv[1], sys.argv[2])
    print(f"Updated {sys.argv[2]}")

if __name__ == "__main__":
    main()
