import json
import os
import sys
import argparse
import re
import glob
import math
import openpyxl
from openpyxl.utils import get_column_letter

DEFAULT_EXPORT_CONFIG = {
    "default_output_xlsx": r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\result_fp16_xl_0228_spec.xlsx",
    "default_input_jsons": [r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\result_fp16_xl_0228_spec.json"],
    "default_input_globs": [],
    "default_input_dirs": [],
    "default_recursive": False,
    "rows_path": "responses",
    "columns": [
        {"header": "bag_name", "path": "wide", "transforms": ["bag_name"]},
        {"header": "image_name", "path": "wide", "transforms": ["basename"]},
        {"header": "inferenced_result", "path": "inferenced_result"},
    ],
    "column_letters": "ABC",
    "sort_by": ["bag_name", "image_name"],
    "sheet_name": "Results",
    "auto_width": True,
    "auto_height": True,
    "fixed_col_width": 20,
    "min_col_width": 8,
    "max_col_width": 80,
    "base_row_height": 15.0,
    "min_row_height": 15.0,
    "max_row_height": 120.0,
}

def extract_bag_name(path: str) -> str:
    # Example: /opt/update/vlm_bag/20260131-111015_LSJE36091NS106269/Images_resize/camera_forward_wide/1769829000.584819.png
    parts = path.replace('\\', '/').split('/')
    try:
        if 'vlm_bag' in parts:
            idx = parts.index('vlm_bag')
            if idx + 1 < len(parts):
                return parts[idx + 1]
    except ValueError:
        pass
    return "Unknown"

_PATH_TOKEN_RE = re.compile(r"\.|\[|\]")

def _parse_path_tokens(path: str):
    if path is None:
        return []
    path = str(path).strip()
    if not path:
        return []
    raw = [t for t in _PATH_TOKEN_RE.split(path) if t != ""]
    tokens = []
    for t in raw:
        if t.isdigit():
            tokens.append(int(t))
        else:
            tokens.append(t)
    return tokens

def get_by_path(obj, path: str, default=""):
    cur = obj
    for tok in _parse_path_tokens(path):
        if cur is None:
            return default
        if isinstance(tok, int):
            if isinstance(cur, (list, tuple)) and 0 <= tok < len(cur):
                cur = cur[tok]
            else:
                return default
        else:
            if isinstance(cur, dict) and tok in cur:
                cur = cur[tok]
            else:
                return default
    return default if cur is None else cur

def _apply_transform(value, transform: str):
    name = (transform or "").strip()
    if not name:
        return value
    if name == "basename":
        return os.path.basename(str(value)) if value is not None else ""
    if name == "bag_name":
        return extract_bag_name(str(value)) if value is not None else "Unknown"
    if name == "str":
        return "" if value is None else str(value)
    if name == "json":
        try:
            return json.dumps(value, ensure_ascii=False)
        except Exception:
            return "" if value is None else str(value)
    return value

def _eval_expr(row_obj, expr: str, default=""):
    if expr is None:
        return default
    expr = str(expr).strip()
    if not expr:
        return default
    parts = [p.strip() for p in expr.split("|") if p.strip() != ""]
    if not parts:
        return default
    value = get_by_path(row_obj, parts[0], default=default)
    for t in parts[1:]:
        value = _apply_transform(value, t)
    return value

def _column_obj_to_tuple(spec):
    if isinstance(spec, dict):
        header = str(spec.get("header", "")).strip()
        path = str(spec.get("path", "")).strip()
        transforms = spec.get("transforms", [])
        if transforms is None:
            transforms = []
        if not isinstance(transforms, (list, tuple)):
            transforms = [transforms]
        transforms = [str(t).strip() for t in transforms if str(t).strip() != ""]
        if not header:
            raise ValueError(f"Invalid column object (empty header): {spec}")
        if not path:
            raise ValueError(f"Invalid column object (empty path): {spec}")
        expr = path + ("|" + "|".join(transforms) if transforms else "")
        return (header, expr)
    if isinstance(spec, (list, tuple)) and len(spec) == 2:
        header = str(spec[0]).strip()
        expr = str(spec[1]).strip()
        if not header:
            raise ValueError(f"Invalid column tuple (empty header): {spec}")
        if not expr:
            raise ValueError(f"Invalid column tuple (empty expr): {spec}")
        return (header, expr)
    spec = str(spec).strip()
    if not spec:
        return None
    if "=" not in spec:
        raise ValueError(f"Invalid --column spec (missing '='): {spec}")
    header, expr = spec.split("=", 1)
    header = header.strip()
    expr = expr.strip()
    if not header:
        raise ValueError(f"Invalid --column spec (empty header): {spec}")
    if not expr:
        raise ValueError(f"Invalid --column spec (empty expr): {spec}")
    return (header, expr)

def _select_columns_by_letters(columns, letters: str):
    if letters is None:
        return list(columns)
    letters = str(letters).strip()
    if not letters:
        return list(columns)
    picked = []
    used = set()
    for ch in letters.upper():
        if not ("A" <= ch <= "Z"):
            continue
        idx = ord(ch) - ord("A")
        if idx < 0 or idx >= len(columns):
            continue
        if idx in used:
            continue
        used.add(idx)
        picked.append(columns[idx])
    return picked if picked else list(columns)

def _collect_json_inputs(
    *,
    positional,
    config_jsons,
    globs,
    dirs,
    recursive: bool,
):
    files = []

    for p in positional or []:
        if p:
            files.append(p)

    for p in config_jsons or []:
        if p:
            files.append(p)

    for pat in globs or []:
        if not pat:
            continue
        matched = glob.glob(pat, recursive=recursive)
        files.extend(matched)

    for d in dirs or []:
        if not d:
            continue
        d = os.path.abspath(d)
        pat = os.path.join(d, "**", "*.json") if recursive else os.path.join(d, "*.json")
        matched = glob.glob(pat, recursive=recursive)
        files.extend(matched)

    norm = []
    seen = set()
    for f in files:
        if not f:
            continue
        ap = os.path.abspath(f)
        key = ap.lower()
        if key in seen:
            continue
        seen.add(key)
        norm.append(ap)

    norm.sort()
    return norm

def _parse_column_specs(column_specs):
    if not column_specs:
        return [
            ("bag_name", "wide|bag_name"),
            ("image_name", "wide|basename"),
            ("inferenced_result", "inferenced_result"),
            ("full_path", "wide"),
        ]
    out = []
    for spec in column_specs:
        if spec is None:
            continue
        tup = _column_obj_to_tuple(spec)
        if tup is None:
            continue
        out.append(tup)
    return out

def _parse_sort_specs(sort_specs, headers):
    if not sort_specs:
        return []
    header_set = set(headers)
    parsed = []
    for s in sort_specs:
        if s is None:
            continue
        s = str(s).strip()
        if not s:
            continue
        reverse = s.startswith("-")
        key = s[1:] if reverse else s
        if key not in header_set:
            raise ValueError(f"Invalid --sort-by '{s}': unknown column header '{key}'")
        parsed.append((key, reverse))
    return parsed

def _parse_image_timestamp(value):
    if value is None:
        return None
    name = os.path.basename(str(value))
    m = re.search(r"(\d+(?:\.\d+)?)", name)
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None

def _sort_value_for_key(key, value):
    if key == "image_name":
        ts = _parse_image_timestamp(value)
        if ts is not None:
            return (0, ts)
        return (1, str(value))
    return (0, str(value))

def _sort_rows(rows, sort_specs):
    if not sort_specs:
        return rows
    out = list(rows)
    for key, reverse in reversed(sort_specs):
        out.sort(
            key=lambda r: (r.get(key) is None, _sort_value_for_key(key, r.get(key, ""))),
            reverse=reverse,
        )
    return out

def _set_fixed_column_widths(ws, headers, width: int):
    for col_idx, _ in enumerate(headers, 1):
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width

def _set_auto_column_widths(ws, rows, headers, min_width: int, max_width: int):
    max_lens = [len(str(h)) for h in headers]
    for r in rows:
        for idx, h in enumerate(headers):
            v = r.get(h, "")
            max_lens[idx] = max(max_lens[idx], len(str(v)))
    for col_idx, w in enumerate(max_lens, 1):
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = max(min_width, min(max_width, w + 2))

def _get_column_width(ws, col_idx: int, default_width: float = 10.0) -> float:
    col_letter = get_column_letter(col_idx)
    w = ws.column_dimensions[col_letter].width
    try:
        return float(w) if w is not None else float(default_width)
    except Exception:
        return float(default_width)

def _estimate_cell_lines(text: str, col_width: float) -> int:
    if text is None:
        return 1
    s = str(text)
    if s == "":
        return 1
    width = max(1, int(col_width))
    total = 0
    for line in s.splitlines() or [""]:
        total += max(1, int(math.ceil(len(line) / width)))
    return max(1, total)

def _set_auto_row_heights(ws, headers, start_row: int, end_row: int, base_height: float, min_height: float, max_height: float):
    wrap = openpyxl.styles.Alignment(wrap_text=True, vertical="top")
    for row_idx in range(start_row, end_row + 1):
        max_lines = 1
        for col_idx, _ in enumerate(headers, 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.alignment = wrap
            col_w = _get_column_width(ws, col_idx)
            max_lines = max(max_lines, _estimate_cell_lines(cell.value, col_w))
        height = max(min_height, min(max_height, float(base_height) * float(max_lines)))
        ws.row_dimensions[row_idx].height = height

def json_to_excel(
    json_files,
    output_xlsx,
    *,
    rows_path: str = "responses",
    column_specs=None,
    sort_by=None,
    sheet_name: str = "Results",
    fixed_col_width: int = 20,
    auto_width: bool = False,
    auto_height: bool = False,
    min_col_width: int = 8,
    max_col_width: int = 80,
    base_row_height: float = 15.0,
    min_row_height: float = 15.0,
    max_row_height: float = 120.0,
):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    
    columns = _parse_column_specs(column_specs)
    headers = [h for h, _ in columns]
    ws.append(headers)
    
    # Make headers bold
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = openpyxl.styles.Font(bold=True)
    
    row_dicts = []
    
    for jf in json_files:
        if not os.path.exists(jf):
            print(f"Warning: File {jf} not found. Skipping.")
            continue
            
        try:
            with open(jf, 'r', encoding='utf-8') as f:
                data = json.load(f)
                
            responses = get_by_path(data, rows_path, default=[])
            if not isinstance(responses, list):
                print(f"Warning: {jf} -> {rows_path} is not a list. Skipping.")
                continue
            print(f"Processing {jf}: {len(responses)} responses found.")
            
            for resp in responses:
                if not isinstance(resp, dict):
                    continue
                row = {}
                for header, expr in columns:
                    row[header] = _eval_expr(resp, expr, default="")
                row_dicts.append(row)
                
        except Exception as e:
            print(f"Error processing {jf}: {e}")

    try:
        sort_specs = _parse_sort_specs(sort_by, headers)
    except Exception as e:
        print(f"Error parsing --sort-by: {e}")
        sort_specs = []
    row_dicts = _sort_rows(row_dicts, sort_specs)

    if not row_dicts:
        print("No data found to write.")
        return

    for r in row_dicts:
        ws.append([r.get(h, "") for h in headers])

    if auto_width:
        _set_auto_column_widths(ws, row_dicts, headers, min_col_width, max_col_width)
    else:
        _set_fixed_column_widths(ws, headers, fixed_col_width)

    if auto_height:
        _set_auto_row_heights(ws, headers, 1, len(row_dicts) + 1, base_row_height, min_row_height, max_row_height)

    wb.save(output_xlsx)
    print(f"Successfully wrote {len(row_dicts)} rows to {output_xlsx}")

def convert(input_json_paths, output_xlsx, rows_path="responses",
            column_specs=None, sort_by=None, sheet_name="Results"):
    """供自动化流水线调用的简化接口。

    Args:
        input_json_paths: JSON 文件路径列表
        output_xlsx: 输出 Excel 路径
        rows_path: JSON 中行数据的键路径
        column_specs: 列规范列表，None 时使用默认 ABC 三列
        sort_by: 排序键列表
    """
    if isinstance(input_json_paths, str):
        input_json_paths = [input_json_paths]
    if column_specs is None:
        column_specs = [
            {"header": "bag_name", "path": "wide", "transforms": ["bag_name"]},
            {"header": "image_name", "path": "wide", "transforms": ["basename"]},
            {"header": "inferenced_result", "path": "inferenced_result"},
        ]
    if sort_by is None:
        sort_by = ["bag_name", "image_name"]
    json_to_excel(
        input_json_paths,
        output_xlsx,
        rows_path=rows_path,
        column_specs=column_specs,
        sort_by=sort_by,
        sheet_name=sheet_name,
        auto_width=True,
        auto_height=True,
        min_col_width=8,
        max_col_width=80,
    )


def main():
    parser = argparse.ArgumentParser(description="Convert VLM JSON results to an Excel table.")
    parser.add_argument("output_xlsx", nargs="?", default=None, help="Output .xlsx path (optional if using script config)")
    parser.add_argument("input_jsons", nargs="*", help="Input JSON file(s) (optional if using script config)")
    parser.add_argument("--input-glob", action="append", default=None, help="Glob pattern to add input JSONs (repeatable)")
    parser.add_argument("--input-dir", action="append", default=None, help="Directory to scan for *.json (repeatable)")
    parser.add_argument("--recursive", action="store_true", default=None, help="Enable recursive glob/dir scan (default: from script config)")
    parser.add_argument("--rows-path", default=None, help="Path to the list of rows (default: from script config)")
    parser.add_argument(
        "--cols",
        default=None,
        help="Select default columns by letters, e.g. ABCD or CAB (default: from script config)",
    )
    parser.add_argument(
        "--column",
        action="append",
        dest="columns",
        default=None,
        help="Column spec: header=path|transform1|transform2 (repeatable). If not provided, use script config.",
    )
    parser.add_argument(
        "--sort-by",
        action="append",
        dest="sort_by",
        default=None,
        help="Sort by header name. Prefix with '-' for descending. Repeatable for multi-key sort.",
    )
    parser.add_argument("--sheet-name", default=None, help="Excel sheet name (default: from script config)")
    parser.add_argument("--fixed-col-width", type=int, default=None, help="Fixed column width (default: from script config)")
    parser.add_argument("--auto-width", action="store_true", default=None, help="Auto-size columns based on content")
    parser.add_argument("--auto-height", action="store_true", default=None, help="Auto-size row heights based on content")
    parser.add_argument("--min-col-width", type=int, default=None, help="Min width for --auto-width (default: from script config)")
    parser.add_argument("--max-col-width", type=int, default=None, help="Max width for --auto-width (default: from script config)")
    parser.add_argument("--base-row-height", type=float, default=None, help="Base row height for --auto-height (default: from script config)")
    parser.add_argument("--min-row-height", type=float, default=None, help="Min row height for --auto-height (default: from script config)")
    parser.add_argument("--max-row-height", type=float, default=None, help="Max row height for --auto-height (default: from script config)")

    args = parser.parse_args()

    cfg = {
        **DEFAULT_EXPORT_CONFIG,
        "columns": list(DEFAULT_EXPORT_CONFIG.get("columns", [])),
        "sort_by": list(DEFAULT_EXPORT_CONFIG.get("sort_by", [])),
    }

    try:
        output_xlsx = args.output_xlsx if args.output_xlsx else cfg.get("default_output_xlsx", "")

        recursive = args.recursive if args.recursive is not None else cfg.get("default_recursive", False)
        input_jsons = _collect_json_inputs(
            positional=args.input_jsons,
            config_jsons=cfg.get("default_input_jsons", []),
            globs=(args.input_glob if args.input_glob is not None else cfg.get("default_input_globs", [])),
            dirs=(args.input_dir if args.input_dir is not None else cfg.get("default_input_dirs", [])),
            recursive=recursive,
        )

        if not input_jsons:
            raise ValueError("No input JSON files. Provide input_jsons or set DEFAULT_EXPORT_CONFIG['default_input_jsons'].")
        if not output_xlsx:
            raise ValueError("No output xlsx path. Provide output_xlsx or set DEFAULT_EXPORT_CONFIG['default_output_xlsx'].")

        column_specs = args.columns
        if column_specs is None:
            column_specs = _select_columns_by_letters(
                cfg["columns"],
                args.cols if args.cols is not None else cfg.get("column_letters"),
            )

        json_to_excel(
            input_jsons,
            output_xlsx,
            rows_path=args.rows_path if args.rows_path is not None else cfg["rows_path"],
            column_specs=column_specs,
            sort_by=args.sort_by if args.sort_by is not None else cfg["sort_by"],
            sheet_name=args.sheet_name if args.sheet_name is not None else cfg["sheet_name"],
            fixed_col_width=args.fixed_col_width if args.fixed_col_width is not None else cfg["fixed_col_width"],
            auto_width=args.auto_width if args.auto_width is not None else cfg["auto_width"],
            auto_height=args.auto_height if args.auto_height is not None else cfg["auto_height"],
            min_col_width=args.min_col_width if args.min_col_width is not None else cfg["min_col_width"],
            max_col_width=args.max_col_width if args.max_col_width is not None else cfg["max_col_width"],
            base_row_height=args.base_row_height if args.base_row_height is not None else cfg["base_row_height"],
            min_row_height=args.min_row_height if args.min_row_height is not None else cfg["min_row_height"],
            max_row_height=args.max_row_height if args.max_row_height is not None else cfg["max_row_height"],
        )
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(2)

if __name__ == "__main__":
    main()
