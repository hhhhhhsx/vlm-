import argparse
import json
import os
from pathlib import Path
import json_to_excel_cloud as jtec

DEFAULT_LOG = r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\output-test_label5-20260226-1852.log"
DEFAULT_OUT = r"C:\Users\13454\Downloads\vlm_eval\vlm_eval\output-test_label5-20260226-1852.xlsx"

def extract_json_objects(text: str):
    decoder = json.JSONDecoder()
    idx = 0
    objs = []
    length = len(text)
    while idx < length:
        ch = text[idx]
        if ch not in "{[":
            idx += 1
            continue
        try:
            obj, end = decoder.raw_decode(text[idx:])
            objs.append(obj)
            idx += end
        except json.JSONDecodeError:
            idx += 1
    return objs

def collect_rows(objs):
    rows = []
    for obj in objs:
        if not isinstance(obj, dict):
            continue
        if "result" in obj and isinstance(obj["result"], list):
            rows.extend([r for r in obj["result"] if isinstance(r, dict)])
            continue
        if "responses" in obj and isinstance(obj["responses"], list):
            rows.extend([r for r in obj["responses"] if isinstance(r, dict)])
            continue
    return rows

def parse_log_rows(text: str):
    rows = []
    current_bag = None
    current_img = None
    collecting = False
    buf = []
    for raw in text.splitlines():
        line = raw.strip("\n")
        if line.startswith("path_name:"):
            current_bag = line.split(":", 1)[1].strip()
            continue
        if line.startswith("img_name:"):
            current_img = line.split(":", 1)[1].strip()
            continue
        if line.startswith("response:"):
            content = line.split(":", 1)[1].strip()
            if content:
                if content.startswith("```") and content.count("```") >= 2:
                    response = content
                    if current_bag and current_img:
                        img = current_img
                        if not img.lower().endswith((".png", ".jpg", ".jpeg")):
                            img = f"{img}.png"
                        wide = f"{current_bag}/Images_resize/{img}"
                        rows.append({"wide": wide, "inferenced_result": response})
                    continue
                collecting = True
                buf = [content]
            else:
                collecting = True
                buf = []
            continue
        if collecting:
            buf.append(line)
            if line.strip() == "```":
                collecting = False
                response = "\n".join(buf).strip()
                if current_bag and current_img and response:
                    img = current_img
                    if not img.lower().endswith((".png", ".jpg", ".jpeg")):
                        img = f"{img}.png"
                    wide = f"{current_bag}/Images_resize/{img}"
                    rows.append({"wide": wide, "inferenced_result": response})
    return rows

def main():
    parser = argparse.ArgumentParser(description="Extract JSON from log and export to xlsx.")
    parser.add_argument("--log", default=DEFAULT_LOG, help="Log file path")
    parser.add_argument("--output-xlsx", default=DEFAULT_OUT, help="Output xlsx path")
    parser.add_argument("--output-json", default=None, help="Output extracted json path")
    args = parser.parse_args()

    log_path = Path(args.log)
    if not log_path.exists():
        raise FileNotFoundError(f"log not found: {log_path}")
    text = log_path.read_text(encoding="utf-8", errors="ignore")
    objs = extract_json_objects(text)
    rows = collect_rows(objs)
    if not rows:
        rows = parse_log_rows(text)
    if not rows:
        print("no rows extracted")
        return

    out_xlsx = Path(args.output_xlsx)
    out_json = Path(args.output_json) if args.output_json else out_xlsx.with_suffix(".extracted.json")
    out_json.write_text(json.dumps({"result": rows}, ensure_ascii=False), encoding="utf-8")

    cfg = jtec.DEFAULT_EXPORT_CONFIG
    jtec.json_to_excel(
        [str(out_json)],
        str(out_xlsx),
        rows_path="result",
        column_specs=list(cfg.get("columns", [])),
        sort_by=list(cfg.get("sort_by", [])),
        sheet_name=cfg.get("sheet_name", "Results"),
        fixed_col_width=int(cfg.get("fixed_col_width", 20)),
        auto_width=bool(cfg.get("auto_width", False)),
        auto_height=bool(cfg.get("auto_height", False)),
        min_col_width=int(cfg.get("min_col_width", 8)),
        max_col_width=int(cfg.get("max_col_width", 80)),
        base_row_height=float(cfg.get("base_row_height", 15.0)),
        min_row_height=float(cfg.get("min_row_height", 15.0)),
        max_row_height=float(cfg.get("max_row_height", 120.0)),
    )

if __name__ == "__main__":
    main()
