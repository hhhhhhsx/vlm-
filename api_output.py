#!/usr/bin/env python3
"""结果输出接口 - 供 Ubuntu 上位机回传结果到 Windows/云端。

功能:
  - 打包评测结果 (指标 + Excel 文件)
  - 通过 SSH/HTTP 回传到远程端
  - 支持查询任务状态

输出文件命名:
  - 结果目录: results/{task_id}/
  - 指标文件: results/{task_id}/metrics.json
  - 结果包: results/{task_id}/result_package.zip

用法:
  # 作为模块调用
  from api_output import package_results, send_results
  package = package_results(task_id)
  send_results(package, remote_config)

  # 命令行
  python api_output.py --task-id 20260227_123456_qwen3_vl_fp8_xl --send
"""
import json
import logging
import os
import shutil
import sys
import zipfile
from datetime import datetime
from dataclasses import dataclass, asdict
from typing import Optional, List, Dict, Any

# 确保项目根目录在 sys.path
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

logger = logging.getLogger("vlm_eval_pipeline")


@dataclass
class EvalResult:
    """评测结果数据结构。"""
    task_id: str
    status: str                     # "completed", "running", "failed"
    timestamp: str                  # 完成时间
    model: str
    test_set: str
    prompt_type: str
    bag_level: bool
    # 评测指标
    metrics: Dict[str, Any]
    # 文件路径
    result_dir: str
    excel_files: List[str]
    report_file: str
    # 打包文件
    package_path: Optional[str]


def get_task_status(task_id: str, results_dir: str = "./results") -> str:
    """获取任务状态。
    
    状态优先级:
      1. 如果有 metrics.json/metrics_report.txt -> completed
      2. 如果有 state.json 且有 error -> failed
      3. 如果有 state.json -> 返回 state.json 中的状态
      4. 如果有日志文件 -> running
      5. 否则 -> not_found
    
    Args:
        task_id: 任务 ID
        results_dir: 结果目录
    
    Returns:
        str: "completed", "created", "inferencing", "processing", "running", "failed", "not_found"
    """
    task_dir = os.path.join(results_dir, task_id)
    
    if not os.path.exists(task_dir):
        return "not_found"
    
    metrics_file = os.path.join(task_dir, "metrics.json")
    report_file = os.path.join(task_dir, "metrics_report.txt")
    state_file = os.path.join(task_dir, "state.json")
    
    # 优先检查是否已完成
    if os.path.exists(metrics_file) or os.path.exists(report_file):
        return "completed"
    
    # 检查 state.json
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                state_data = json.load(f)
            if state_data.get("error"):
                return "failed"
            return state_data.get("state", "created")
        except Exception:
            pass
    
    # 检查是否有进行中的日志
    log_file = os.path.join(results_dir, "logs", f"run_{task_id}.log")
    if os.path.exists(log_file):
        return "running"
    
    return "failed"


def load_task_state(task_id: str, results_dir: str = "./results") -> Dict[str, Any]:
    """加载任务状态详情。
    
    Args:
        task_id: 任务 ID
        results_dir: 结果目录
    
    Returns:
        dict: 状态详情，如果不存在返回空字典
    """
    task_dir = os.path.join(results_dir, task_id)
    state_file = os.path.join(task_dir, "state.json")
    
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    
    return {}


def load_metrics(task_id: str, results_dir: str = "./results") -> Dict[str, Any]:
    """加载评测指标。
    
    Args:
        task_id: 任务 ID
        results_dir: 结果目录
    
    Returns:
        dict: 评测指标字典
    """
    task_dir = os.path.join(results_dir, task_id)
    metrics_file = os.path.join(task_dir, "metrics.json")
    
    # 优先读取 metrics.json
    if os.path.exists(metrics_file):
        with open(metrics_file, "r", encoding="utf-8") as f:
            return json.load(f)
    
    # 备选: 解析 metrics_report.txt
    report_file = os.path.join(task_dir, "metrics_report.txt")
    if os.path.exists(report_file):
        metrics = {}
        with open(report_file, "r", encoding="utf-8") as f:
            content = f.read()
        
        # 简单解析
        import re
        
        # TP/FP/TN/FN
        m = re.search(r"TP=(\d+)\s+FP=(\d+)\s+TN=(\d+)\s+FN=(\d+)\s+Skip=(\d+)", content)
        if m:
            metrics["tp"] = int(m.group(1))
            metrics["fp"] = int(m.group(2))
            metrics["tn"] = int(m.group(3))
            metrics["fn"] = int(m.group(4))
            metrics["skip"] = int(m.group(5))
        
        # 百分比指标
        for key in ["准确率", "精确率", "召回率", "误检率", "漏检率"]:
            m = re.search(rf"{key}[^:]*:\s*([\d.]+)%", content)
            if m:
                metrics[key] = float(m.group(1))
        
        return metrics
    
    return {}


def list_result_files(task_id: str, results_dir: str = "./results") -> Dict[str, List[str]]:
    """列出任务结果文件。
    
    Args:
        task_id: 任务 ID
        results_dir: 结果目录
    
    Returns:
        dict: {"excel": [...], "json": [...], "txt": [...]}
    """
    task_dir = os.path.join(results_dir, task_id)
    
    if not os.path.exists(task_dir):
        return {"excel": [], "json": [], "txt": []}
    
    files = {"excel": [], "json": [], "txt": []}
    
    for f in os.listdir(task_dir):
        full_path = os.path.join(task_dir, f)
        if not os.path.isfile(full_path):
            continue
        
        ext = os.path.splitext(f)[1].lower()
        if ext == ".xlsx":
            files["excel"].append(full_path)
        elif ext == ".json":
            files["json"].append(full_path)
        elif ext == ".txt":
            files["txt"].append(full_path)
    
    return files


def package_results(
    task_id: str,
    results_dir: str = "./results",
    include_excel: bool = True,
    include_json: bool = True,
    include_report: bool = True,
) -> EvalResult:
    """打包评测结果。
    
    Args:
        task_id: 任务 ID
        results_dir: 结果目录
        include_excel: 是否包含 Excel 文件
        include_json: 是否包含 JSON 文件
        include_report: 是否包含报告文件
    
    Returns:
        EvalResult: 评测结果对象
    """
    task_dir = os.path.join(results_dir, task_id)
    status = get_task_status(task_id, results_dir)
    
    # 解析 task_id 获取元信息
    # 格式: {timestamp}_{model}_{prompt_type}
    parts = task_id.rsplit("_", 2)
    if len(parts) >= 3:
        timestamp_str = parts[0]
        model = parts[1]
        prompt_type = parts[2] if parts[2] in ("xl", "lrb") else "xl"
    else:
        timestamp_str = task_id
        model = "unknown"
        prompt_type = "xl"
    
    # 加载指标
    metrics = load_metrics(task_id, results_dir)
    
    # 列出文件
    files = list_result_files(task_id, results_dir)
    
    # 查找报告文件
    report_file = ""
    for txt in files["txt"]:
        if "metrics_report" in txt:
            report_file = txt
            break
    
    result = EvalResult(
        task_id=task_id,
        status=status,
        timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        model=model,
        test_set="",  # TODO: 从配置中读取
        prompt_type=prompt_type,
        bag_level="_bag" in task_id,
        metrics=metrics,
        result_dir=task_dir,
        excel_files=files["excel"],
        report_file=report_file,
        package_path=None,
    )
    
    # 创建 ZIP 包
    if status == "completed":
        package_path = os.path.join(task_dir, f"result_package_{task_id}.zip")
        
        with zipfile.ZipFile(package_path, "w", zipfile.ZIP_DEFLATED) as zf:
            # 添加指标 JSON
            metrics_json = json.dumps(metrics, ensure_ascii=False, indent=2)
            zf.writestr("metrics.json", metrics_json)
            
            # 添加文件
            if include_excel:
                for excel in files["excel"]:
                    zf.write(excel, os.path.basename(excel))
            
            if include_json:
                for jf in files["json"]:
                    zf.write(jf, os.path.basename(jf))
            
            if include_report and report_file:
                zf.write(report_file, os.path.basename(report_file))
            
            # 添加任务配置文件
            for config_dir in ["./configs", "./config"]:
                config_path = os.path.join(config_dir, f"{task_id}.json")
                if os.path.exists(config_path):
                    zf.write(config_path, f"config_{task_id}.json")
                    break
        
        result.package_path = package_path
    
    # 保存 metrics.json (如果不存在)
    metrics_file = os.path.join(task_dir, "metrics.json")
    if not os.path.exists(metrics_file) and metrics:
        with open(metrics_file, "w", encoding="utf-8") as f:
            json.dump(metrics, f, ensure_ascii=False, indent=2)
    
    return result


def send_results_ssh(
    result: EvalResult,
    host: str,
    port: int = 22,
    username: str = "",
    password: str = "",
    remote_dir: str = "/tmp/vlm_results",
) -> Dict[str, Any]:
    """通过 SSH 发送结果到远程主机。
    
    Args:
        result: 评测结果对象
        host: 远程主机 IP
        port: SSH 端口
        username: SSH 用户名
        password: SSH 密码
        remote_dir: 远程目标目录
    
    Returns:
        dict: {"success": bool, "message": str, "remote_path": str}
    """
    if not result.package_path or not os.path.exists(result.package_path):
        return {
            "success": False,
            "message": "结果包不存在",
            "remote_path": "",
        }
    
    try:
        import paramiko
        
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(hostname=host, port=port, username=username, password=password)
        
        sftp = client.open_sftp()
        
        # 创建远程目录
        try:
            sftp.mkdir(remote_dir)
        except Exception:
            pass
        
        remote_path = f"{remote_dir}/{os.path.basename(result.package_path)}"
        sftp.put(result.package_path, remote_path)
        
        sftp.close()
        client.close()
        
        return {
            "success": True,
            "message": "发送成功",
            "remote_path": remote_path,
        }
        
    except Exception as e:
        return {
            "success": False,
            "message": str(e),
            "remote_path": "",
        }


def send_results_http(
    result: EvalResult,
    url: str,
    headers: Optional[Dict] = None,
) -> Dict[str, Any]:
    """通过 HTTP POST 发送结果到远程服务。
    
    Args:
        result: 评测结果对象
        url: 远程 API URL
        headers: HTTP 请求头
    
    Returns:
        dict: {"success": bool, "message": str, "response": dict}
    """
    try:
        import requests
        
        # 发送指标 JSON
        payload = {
            "task_id": result.task_id,
            "status": result.status,
            "timestamp": result.timestamp,
            "model": result.model,
            "prompt_type": result.prompt_type,
            "bag_level": result.bag_level,
            "metrics": result.metrics,
        }
        
        files = {}
        if result.package_path and os.path.exists(result.package_path):
            files["package"] = open(result.package_path, "rb")
        
        response = requests.post(
            url,
            data={"data": json.dumps(payload)},
            files=files,
            headers=headers,
            timeout=60,
        )
        
        if files.get("package"):
            files["package"].close()
        
        return {
            "success": response.status_code == 200,
            "message": response.text,
            "response": response.json() if response.headers.get("content-type", "").startswith("application/json") else {},
        }
        
    except Exception as e:
        return {
            "success": False,
            "message": str(e),
            "response": {},
        }


def get_result_summary(task_id: str, results_dir: str = "./results") -> Dict[str, Any]:
    """获取任务结果摘要 (轻量级,不打包文件)。
    
    Args:
        task_id: 任务 ID
        results_dir: 结果目录
    
    Returns:
        dict: 结果摘要
    """
    status = get_task_status(task_id, results_dir)
    metrics = load_metrics(task_id, results_dir)
    files = list_result_files(task_id, results_dir)
    state_data = load_task_state(task_id, results_dir)
    
    return {
        "task_id": task_id,
        "status": status,
        "metrics": metrics,
        "file_count": {
            "excel": len(files["excel"]),
            "json": len(files["json"]),
            "txt": len(files["txt"]),
        },
        # 来自 state.json 的额外信息
        "created_at": state_data.get("created_at", ""),
        "updated_at": state_data.get("updated_at", ""),
        "llm_engine": state_data.get("llm_engine", ""),
        "vit_engine": state_data.get("vit_engine", ""),
        "prompt_type": state_data.get("prompt_type", ""),
        "prompt_key": state_data.get("prompt_key", ""),
        "bag_count": state_data.get("bag_count", 0),
        "triggered": state_data.get("triggered", False),
        "error": state_data.get("error"),
    }


def run_postprocess(task_id: str, ssh_config: Dict, pipeline_config: Dict,
                     results_dir: str = "./results",
                     run_bag_stats: bool = False) -> Dict[str, Any]:
    """推理完成后的后处理流水线。

    步骤:
      1. SSH 连接域控，下载 result JSON
      2. 调用 postprocessor.run_bag_level_pipeline:
         - JSON → Excel
         - 合并人工标注
         - Bag 级别抽帧 + 标签转布尔
         - 计算评测指标 (TP/FP/TN/FN/准确率等)
         - 推理耗时统计
      3. [可选] bag_true_false_stats 统计所有图片 True/False 比例
      4. 保存 metrics.json，更新 state.json

    Args:
        task_id: 任务 ID
        ssh_config: SSH 连接配置
        pipeline_config: 管道配置
        results_dir: 本地结果目录
        run_bag_stats: 是否运行 bag_true_false_stats (可选)

    Returns:
        dict: {"success": bool, "message": str, "step": str, "metrics": dict}
    """
    from modules.ssh_executor import SSHExecutor
    from modules.postprocessor import run_bag_level_pipeline

    remote_cfg = pipeline_config.get("remote", {})
    local_cfg = pipeline_config.get("local", {})
    remote_work_dir = remote_cfg.get("work_dir", "/opt/m0/VLM_MODEL/vlm_eval")
    remote_result = f"{remote_work_dir}/result_{task_id}.json"
    human_labels_xlsx = local_cfg.get(
        "human_labels_xlsx",
        "/opt/m0/VLM_MODEL/vlm_eval/施工_人工标注list.xlsx",
    )

    task_dir = os.path.join(results_dir, task_id)
    os.makedirs(task_dir, exist_ok=True)
    state_file = os.path.join(task_dir, "state.json")

    def _update_state(state, msg=None):
        if os.path.exists(state_file):
            with open(state_file, "r", encoding="utf-8") as f:
                sd = json.load(f)
        else:
            sd = {"task_id": task_id}
        sd["state"] = state
        sd["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if msg:
            sd["postprocess_message"] = msg
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump(sd, f, ensure_ascii=False, indent=2)

    ssh = None
    try:
        # ---- 1. SSH 连接域控，下载结果 ----
        ssh = SSHExecutor(
            host=ssh_config["host"],
            port=ssh_config.get("port", 22),
            username=ssh_config["username"],
            password=ssh_config["password"],
            timeout=ssh_config.get("timeout", 30),
        )
        ssh.connect()
        logger.info("[postprocess] SSH 已连接: %s", ssh_config["host"])

        # 检查 result JSON 是否存在
        exit_code, stdout, _ = ssh.execute(
            f'test -f "{remote_result}" && echo "EXISTS" || echo "NOT_FOUND"',
            realtime_output=False,
        )
        if "EXISTS" not in stdout:
            _update_state("inferencing", "推理尚未完成")
            return {"success": False, "message": "推理尚未完成，结果文件不存在", "step": "check"}

        # 下载 result JSON
        _update_state("processing", "正在下载结果")
        local_json = os.path.join(task_dir, f"result_{task_id}.json")
        ssh.download_file(remote_result, local_json)
        logger.info("[postprocess] 已下载: %s", local_json)
        ssh.close()
        ssh = None

        # ---- 2. 完整后处理流水线 ----
        _update_state("processing", "正在计算评测指标")

        # 从 state.json 获取任务参数
        state_data = load_task_state(task_id, results_dir)
        prompt_type = state_data.get("prompt_type", "xl")
        match_mode = "dict" if prompt_type == "lrb" else "classes"
        sample_interval = state_data.get("sample_interval", 1.0)
        sample_mode = state_data.get("sample_mode", "time")

        metrics = run_bag_level_pipeline(
            result_json_path=local_json,
            output_dir=task_dir,
            human_labels_xlsx=human_labels_xlsx,
            sample_interval=sample_interval or 1.0,
            sample_mode=sample_mode or "time",
            match_mode=match_mode,
        )
        logger.info("[postprocess] 评测指标计算完成")

        # ---- 3. [可选] bag_true_false_stats ----
        bag_stats_result = None
        if run_bag_stats:
            _update_state("processing", "正在统计 Bag True/False 比例")
            import bag_true_false_stats
            import openpyxl

            # 在原始 Excel 上运行统计
            raw_xlsx = os.path.join(task_dir, "01_result_raw.xlsx")
            final_xlsx = os.path.join(task_dir, "推理结果统计.xlsx")
            if os.path.exists(raw_xlsx):
                wb_raw = openpyxl.load_workbook(raw_xlsx)
                ws = wb_raw[wb_raw.sheetnames[0]]

                bag_col = bag_true_false_stats._resolve_col(ws, "A")
                model_col = bag_true_false_stats._resolve_col(ws, "C")
                out_bool_col = ws.max_column + 1

                ws.cell(row=1, column=out_bool_col, value="模型推理_all_bool")

                stats = {}
                for r in range(2, ws.max_row + 1):
                    bag = ws.cell(row=r, column=bag_col).value
                    if bag is None or str(bag).strip() == "":
                        continue
                    model_val = ws.cell(row=r, column=model_col).value
                    if model_val is None or str(model_val).strip() == "":
                        continue
                    key = str(bag).strip()
                    if key not in stats:
                        stats[key] = [0, 0]
                    is_true = bag_true_false_stats._is_match(
                        model_val, match_mode, bag_true_false_stats.TARGET_KEY
                    )
                    ws.cell(row=r, column=out_bool_col, value=bool(is_true))
                    if is_true:
                        stats[key][0] += 1
                    else:
                        stats[key][1] += 1

                wb_raw.save(raw_xlsx)

                # 写入到 "推理结果统计.xlsx" 的 "比例统计" sheet
                if os.path.exists(final_xlsx):
                    wb_final = openpyxl.load_workbook(final_xlsx)
                    sheet_name = "比例统计"
                    if sheet_name in wb_final.sheetnames:
                        ws_out = wb_final[sheet_name]
                        ws_out.delete_rows(1, ws_out.max_row)
                    else:
                        ws_out = wb_final.create_sheet(sheet_name)

                    ws_out.append(["bag_name", "true_count", "false_count", "total",
                                    "true_percent", "false_percent"])
                    for bag in sorted(stats.keys()):
                        t, f_cnt = stats[bag]
                        total = t + f_cnt
                        t_pct = round((t / total) * 100, 4) if total else 0.0
                        f_pct = round((f_cnt / total) * 100, 4) if total else 0.0
                        ws_out.append([bag, t, f_cnt, total, t_pct, f_pct])

                    wb_final.save(final_xlsx)

                bag_stats_result = {
                    bag: {"true": s[0], "false": s[1], "total": s[0] + s[1]}
                    for bag, s in stats.items()
                }
                logger.info("[postprocess] Bag True/False 统计完成: %d 个 bag", len(stats))

        # ---- 4. 保存 metrics.json，更新状态 ----
        metrics_file = os.path.join(task_dir, "metrics.json")
        with open(metrics_file, "w", encoding="utf-8") as f:
            json.dump(metrics, f, ensure_ascii=False, indent=2)

        _update_state("completed", "后处理完成")

        result = {
            "success": True,
            "message": "后处理完成",
            "step": "done",
            "metrics": metrics,
        }
        if bag_stats_result:
            result["bag_stats"] = bag_stats_result
        return result

    except Exception as e:
        logger.error("[postprocess] 错误: %s", e, exc_info=True)
        _update_state("failed", str(e))
        return {"success": False, "message": str(e), "step": "error"}
    finally:
        if ssh:
            ssh.close()


def run_postprocess_stream(task_id: str, ssh_config: Dict, pipeline_config: Dict,
                            results_dir: str = "./results",
                            run_bag_stats: bool = False):
    """后处理流水线 - 流式版本，yield 进度事件。

    Yields:
        dict: {"step": str, "message": str, "progress": float, ...}
              最后一条包含 "result" 键。
    """
    from modules.ssh_executor import SSHExecutor
    from modules.postprocessor import run_bag_level_pipeline

    remote_cfg = pipeline_config.get("remote", {})
    local_cfg = pipeline_config.get("local", {})
    remote_work_dir = remote_cfg.get("work_dir", "/opt/m0/VLM_MODEL/vlm_eval")
    remote_result = f"{remote_work_dir}/result_{task_id}.json"
    human_labels_xlsx = local_cfg.get(
        "human_labels_xlsx",
        "/opt/m0/VLM_MODEL/vlm_eval/施工_人工标注list.xlsx",
    )

    task_dir = os.path.join(results_dir, task_id)
    os.makedirs(task_dir, exist_ok=True)
    state_file = os.path.join(task_dir, "state.json")

    def _update_state(state, msg=None):
        if os.path.exists(state_file):
            with open(state_file, "r", encoding="utf-8") as f:
                sd = json.load(f)
        else:
            sd = {"task_id": task_id}
        sd["state"] = state
        sd["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if msg:
            sd["postprocess_message"] = msg
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump(sd, f, ensure_ascii=False, indent=2)

    # 用列表收集 pipeline 内部回调产生的进度
    _pipeline_progress = []

    def _on_pipeline_progress(step, msg, pct):
        _pipeline_progress.append({"step": step, "message": msg, "progress": pct})

    ssh = None
    try:
        # ---- 1. SSH 下载结果 ----
        yield {"step": "connect", "message": "连接域控制器...", "progress": 0.0}

        ssh = SSHExecutor(
            host=ssh_config["host"],
            port=ssh_config.get("port", 22),
            username=ssh_config["username"],
            password=ssh_config["password"],
            timeout=ssh_config.get("timeout", 30),
        )
        ssh.connect()

        exit_code, stdout, _ = ssh.execute(
            f'test -f "{remote_result}" && echo "EXISTS" || echo "NOT_FOUND"',
            realtime_output=False,
        )
        if "EXISTS" not in stdout:
            _update_state("inferencing", "推理尚未完成")
            yield {"step": "error", "message": "推理尚未完成，结果文件不存在", "progress": 0,
                   "result": {"success": False, "message": "推理尚未完成，结果文件不存在"}}
            return

        yield {"step": "download", "message": "正在下载推理结果...", "progress": 0.02}
        _update_state("processing", "正在下载结果")
        local_json = os.path.join(task_dir, f"result_{task_id}.json")
        ssh.download_file(remote_result, local_json)
        ssh.close()
        ssh = None

        # ---- 2. 后处理流水线 ----
        yield {"step": "pipeline", "message": "开始后处理流水线...", "progress": 0.05}
        _update_state("processing", "正在计算评测指标")

        state_data = load_task_state(task_id, results_dir)
        prompt_type = state_data.get("prompt_type", "xl")
        match_mode = "dict" if prompt_type == "lrb" else "classes"
        sample_interval = state_data.get("sample_interval", 1.0)
        sample_mode = state_data.get("sample_mode", "time")

        # 在线程中运行 pipeline，主线程定时检查进度
        import threading
        pipeline_result = [None]
        pipeline_error = [None]

        def _run():
            try:
                pipeline_result[0] = run_bag_level_pipeline(
                    result_json_path=local_json,
                    output_dir=task_dir,
                    human_labels_xlsx=human_labels_xlsx,
                    sample_interval=sample_interval or 1.0,
                    sample_mode=sample_mode or "time",
                    match_mode=match_mode,
                    progress_callback=_on_pipeline_progress,
                )
            except Exception as exc:
                pipeline_error[0] = exc

        t = threading.Thread(target=_run, daemon=True)
        t.start()

        last_sent = -1
        while t.is_alive():
            t.join(timeout=0.5)
            # 发送 pipeline 内部最新进度
            if len(_pipeline_progress) > last_sent + 1:
                for i in range(last_sent + 1, len(_pipeline_progress)):
                    pp = _pipeline_progress[i]
                    # 映射 pipeline 内部 0~1 到总进度 0.05~0.90
                    total_pct = 0.05 + pp["progress"] * 0.85
                    yield {"step": pp["step"], "message": pp["message"], "progress": round(total_pct, 2)}
                last_sent = len(_pipeline_progress) - 1

        # 发送剩余进度
        if len(_pipeline_progress) > last_sent + 1:
            for i in range(last_sent + 1, len(_pipeline_progress)):
                pp = _pipeline_progress[i]
                total_pct = 0.05 + pp["progress"] * 0.85
                yield {"step": pp["step"], "message": pp["message"], "progress": round(total_pct, 2)}

        if pipeline_error[0]:
            raise pipeline_error[0]

        metrics = pipeline_result[0]
        logger.info("[postprocess-stream] 评测指标计算完成")

        # ---- 3. [可选] bag_true_false_stats ----
        if run_bag_stats:
            yield {"step": "bag_stats", "message": "统计 Bag True/False 比例...", "progress": 0.92}
            _update_state("processing", "正在统计 Bag True/False 比例")
            import bag_true_false_stats
            import openpyxl as _openpyxl
            raw_xlsx = os.path.join(task_dir, "01_result_raw.xlsx")
            final_xlsx = os.path.join(task_dir, "推理结果统计.xlsx")
            if os.path.exists(raw_xlsx):
                wb_raw = _openpyxl.load_workbook(raw_xlsx)
                ws = wb_raw[wb_raw.sheetnames[0]]
                bag_col = bag_true_false_stats._resolve_col(ws, "A")
                model_col = bag_true_false_stats._resolve_col(ws, "C")
                out_bool_col = ws.max_column + 1
                ws.cell(row=1, column=out_bool_col, value="模型推理_all_bool")
                stats = {}
                for r in range(2, ws.max_row + 1):
                    bag = ws.cell(row=r, column=bag_col).value
                    if bag is None or str(bag).strip() == "":
                        continue
                    model_val = ws.cell(row=r, column=model_col).value
                    if model_val is None or str(model_val).strip() == "":
                        continue
                    key = str(bag).strip()
                    if key not in stats:
                        stats[key] = [0, 0]
                    is_true = bag_true_false_stats._is_match(
                        model_val, match_mode, bag_true_false_stats.TARGET_KEY
                    )
                    ws.cell(row=r, column=out_bool_col, value=bool(is_true))
                    if is_true:
                        stats[key][0] += 1
                    else:
                        stats[key][1] += 1
                wb_raw.save(raw_xlsx)

                # 写入到 "推理结果统计.xlsx" 的 "比例统计" sheet
                if os.path.exists(final_xlsx):
                    wb_final = _openpyxl.load_workbook(final_xlsx)
                    sheet_name = "比例统计"
                    if sheet_name in wb_final.sheetnames:
                        ws_out = wb_final[sheet_name]
                        ws_out.delete_rows(1, ws_out.max_row)
                    else:
                        ws_out = wb_final.create_sheet(sheet_name)
                    ws_out.append(["bag_name", "true_count", "false_count", "total",
                                    "true_percent", "false_percent"])
                    for bag in sorted(stats.keys()):
                        tc, fc = stats[bag]
                        total = tc + fc
                        t_pct = round((tc / total) * 100, 4) if total else 0.0
                        f_pct = round((fc / total) * 100, 4) if total else 0.0
                        ws_out.append([bag, tc, fc, total, t_pct, f_pct])
                    wb_final.save(final_xlsx)

        # ---- 4. 保存 metrics + 更新状态 ----
        yield {"step": "save", "message": "保存指标数据...", "progress": 0.96}
        metrics_file = os.path.join(task_dir, "metrics.json")
        with open(metrics_file, "w", encoding="utf-8") as f:
            json.dump(metrics, f, ensure_ascii=False, indent=2)

        _update_state("completed", "后处理完成")

        yield {"step": "done", "message": "后处理完成", "progress": 1.0,
               "result": {"success": True, "message": "后处理完成", "metrics": metrics}}

    except Exception as e:
        logger.error("[postprocess-stream] 错误: %s", e, exc_info=True)
        _update_state("failed", str(e))
        yield {"step": "error", "message": str(e), "progress": 0,
               "result": {"success": False, "message": str(e)}}
    finally:
        if ssh:
            ssh.close()


def get_inference_progress(task_id: str, ssh_config: Dict, pipeline_config: Dict,
                           results_dir: str = "./results",
                           log_lines: int = 50) -> Dict[str, Any]:
    """SSH 连接域控，获取推理任务进度。

    检查项:
      1. 推理进程是否在运行
      2. 结果文件是否已生成 (推理完成)
      3. 读取日志尾部

    Args:
        task_id: 任务 ID
        ssh_config: SSH 连接配置
        pipeline_config: 管道配置
        results_dir: 本地结果目录
        log_lines: 读取日志尾部行数

    Returns:
        dict: {"running": bool, "result_exists": bool,
               "log_tail": str, "progress": str, "elapsed": str}
    """
    from modules.ssh_executor import SSHExecutor

    remote_cfg = pipeline_config.get("remote", {})
    remote_work_dir = remote_cfg.get("work_dir", "/opt/m0/VLM_MODEL/vlm_eval")
    remote_result = f"{remote_work_dir}/result_{task_id}.json"
    remote_log = f"{remote_work_dir}/logs/{task_id}.log"

    ssh = None
    try:
        ssh = SSHExecutor(
            host=ssh_config["host"],
            port=ssh_config.get("port", 22),
            username=ssh_config["username"],
            password=ssh_config["password"],
            timeout=ssh_config.get("timeout", 15),
        )
        ssh.connect(max_retries=1)

        # 1. 检查推理进程 (使用 ps + grep 更可靠)
        _, ps_out, _ = ssh.execute(
            f'ps aux | grep -E "python.*vlm_eval.*{task_id}" | grep -v grep || echo "NOT_RUNNING"',
            realtime_output=False,
        )
        running = "NOT_RUNNING" not in ps_out and task_id in ps_out

        # 2. 检查结果文件
        _, chk_out, _ = ssh.execute(
            f'test -f "{remote_result}" && echo "EXISTS" || echo "NOT_FOUND"',
            realtime_output=False,
        )
        result_exists = "EXISTS" in chk_out

        # 3. 读取日志尾部
        _, log_out, _ = ssh.execute(
            f'test -f "{remote_log}" && tail -{log_lines} "{remote_log}" || echo "[日志文件尚未生成]"',
            realtime_output=False,
        )

        # 4. 尝试解析进度信息 (从日志中提取已处理的 bag/图片数)
        progress_info = ""
        import re
        # 常见模式: "Processing bag X/Y" 或 "处理 X/Y" 或数字统计
        lines = log_out.strip().split("\n")
        for line in reversed(lines):
            # 匹配常见进度模式
            m = re.search(r'(\d+)\s*/\s*(\d+)', line)
            if m:
                done, total = int(m.group(1)), int(m.group(2))
                progress_info = f"{done}/{total}"
                break
            # 匹配 bag 处理
            m = re.search(r'[Bb]ag.*?(\d+)', line)
            if m:
                progress_info = line.strip()[-80:]
                break

        # 5. 如果推理完成但本地状态还是 inferencing，自动更新
        if result_exists:
            state_file = os.path.join(results_dir, task_id, "state.json")
            if os.path.exists(state_file):
                try:
                    with open(state_file, "r", encoding="utf-8") as f:
                        sd = json.load(f)
                    if sd.get("state") in ("created", "inferencing"):
                        sd["state"] = "inferencing"
                        sd["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        sd["postprocess_message"] = "推理已完成，等待后处理"
                        with open(state_file, "w", encoding="utf-8") as f:
                            json.dump(sd, f, ensure_ascii=False, indent=2)
                except Exception:
                    pass

        ssh.close()
        ssh = None

        return {
            "task_id": task_id,
            "running": running,
            "result_exists": result_exists,
            "log_tail": log_out.strip(),
            "progress": progress_info,
            "status": "completed" if result_exists else ("running" if running else "unknown"),
        }

    except Exception as e:
        logger.error("[progress] SSH 连接失败: %s", e)
        return {
            "task_id": task_id,
            "running": False,
            "result_exists": False,
            "log_tail": f"[无法连接域控制器: {e}]",
            "progress": "",
            "status": "error",
            "error": str(e),
        }
    finally:
        if ssh:
            ssh.close()


def stop_task(
    task_id: str,
    ssh_config: Dict,
    pipeline_config: Dict,
    results_dir: str = "./results",
) -> Dict[str, Any]:
    """停止正在运行的推理任务。
    
    通过 SSH 连接域控制器，找到并终止与 task_id 相关的 vlm_eval.py 进程。
    
    Args:
        task_id: 任务 ID
        ssh_config: SSH 配置
        pipeline_config: 管道配置
        results_dir: 本地结果目录
    
    Returns:
        dict: {"success": bool, "message": str, "killed_pids": list}
    """
    from modules.ssh_executor import SSHExecutor
    
    ssh = None
    try:
        ssh = SSHExecutor(
            host=ssh_config["host"],
            port=ssh_config.get("port", 22),
            username=ssh_config["username"],
            password=ssh_config["password"],
            timeout=ssh_config.get("timeout", 15),
        )
        ssh.connect(max_retries=1)
        
        # 1. 查找与 task_id 相关的进程 PID
        safe_task_id = task_id.replace('"', '\\"')
        _, ps_out, _ = ssh.execute(
            f'ps aux | grep -F "{safe_task_id}.json" | grep -v grep | awk \'{{print $2}}\'',
            realtime_output=False,
        )
        
        pids = [p.strip() for p in ps_out.strip().split('\n') if p.strip().isdigit()]
        
        if not pids:
            state_file = os.path.join(results_dir, task_id, "state.json")
            if os.path.exists(state_file):
                try:
                    with open(state_file, "r", encoding="utf-8") as f:
                        sd = json.load(f)
                    sd["state"] = "stopped"
                    sd["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    sd["stop_message"] = "用户手动停止（未检测到可终止进程，已标记停止）"
                    with open(state_file, "w", encoding="utf-8") as f:
                        json.dump(sd, f, ensure_ascii=False, indent=2)
                except Exception as e:
                    logger.warning("更新 state.json 失败: %s", e)
            return {
                "success": True,
                "message": f"任务 {task_id} 未检测到运行进程，已标记为停止",
                "killed_pids": [],
            }
        
        # 2. 终止进程
        killed_pids = []
        for pid in pids:
            _, _, _ = ssh.execute(f'kill -9 {pid}', realtime_output=False)
            killed_pids.append(pid)
            logger.info("已终止进程 PID=%s (task=%s)", pid, task_id)
        
        # 3. 更新本地 state.json 状态为 stopped
        state_file = os.path.join(results_dir, task_id, "state.json")
        if os.path.exists(state_file):
            try:
                with open(state_file, "r", encoding="utf-8") as f:
                    sd = json.load(f)
                sd["state"] = "stopped"
                sd["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                sd["stop_message"] = f"用户手动停止，已终止 {len(killed_pids)} 个进程"
                with open(state_file, "w", encoding="utf-8") as f:
                    json.dump(sd, f, ensure_ascii=False, indent=2)
            except Exception as e:
                logger.warning("更新 state.json 失败: %s", e)
        
        ssh.close()
        ssh = None
        
        return {
            "success": True,
            "message": f"已成功停止任务 {task_id}，终止了 {len(killed_pids)} 个进程",
            "killed_pids": killed_pids,
        }
    
    except Exception as e:
        logger.error("[stop_task] 停止任务失败: %s", e)
        return {
            "success": False,
            "message": f"停止任务失败: {e}",
            "killed_pids": [],
            "error": str(e),
        }
    finally:
        if ssh:
            ssh.close()


def delete_task(
    task_id: str,
    ssh_config: Dict,
    pipeline_config: Dict,
    results_dir: str = "./results",
    force_stop: bool = True,
) -> Dict[str, Any]:
    """删除任务目录，可选先尝试停止远端进程。"""
    task_dir = os.path.join(results_dir, task_id)
    if not os.path.exists(task_dir):
        return {"success": False, "message": f"任务不存在: {task_id}"}

    stop_result = None
    if force_stop:
        stop_result = stop_task(
            task_id=task_id,
            ssh_config=ssh_config,
            pipeline_config=pipeline_config,
            results_dir=results_dir,
        )

    try:
        shutil.rmtree(task_dir)
        return {
            "success": True,
            "message": f"任务 {task_id} 已删除",
            "stop_result": stop_result,
        }
    except Exception as e:
        logger.error("[delete_task] 删除任务失败: %s", e)
        return {
            "success": False,
            "message": f"删除任务失败: {e}",
            "error": str(e),
            "stop_result": stop_result,
        }


def list_all_tasks(results_dir: str = "./results") -> List[Dict[str, Any]]:
    """列出所有任务。
    
    Args:
        results_dir: 结果目录
    
    Returns:
        list: 任务列表
    """
    if not os.path.exists(results_dir):
        return []
    
    tasks = []
    for name in os.listdir(results_dir):
        task_dir = os.path.join(results_dir, name)
        if os.path.isdir(task_dir) and name != "logs":
            summary = get_result_summary(name, results_dir)
            tasks.append(summary)
    
    # 按时间倒序排列
    tasks.sort(key=lambda x: x["task_id"], reverse=True)
    return tasks


# ============ HTTP API 端点 (供集成) ============

def create_flask_output_routes(app):
    """为 Flask 应用添加结果输出路由。"""
    try:
        from flask import jsonify, request, send_file
        from flask_cors import CORS
    except ImportError:
        return
    
    # 启用 CORS 支持 (允许跨域访问)
    CORS(app, resources={r"/api/*": {"origins": "*"}})
    
    @app.route("/api/v1/results/list", methods=["GET"])
    def api_list_tasks():
        """列出所有任务。"""
        tasks = list_all_tasks()
        return jsonify({"tasks": tasks})
    
    @app.route("/api/v1/results/<task_id>/status", methods=["GET"])
    def api_task_status(task_id):
        """获取任务状态。"""
        summary = get_result_summary(task_id)
        return jsonify(summary)
    
    @app.route("/api/v1/results/<task_id>/metrics", methods=["GET"])
    def api_task_metrics(task_id):
        """获取任务指标。"""
        metrics = load_metrics(task_id)
        return jsonify({"task_id": task_id, "metrics": metrics})
    
    @app.route("/api/v1/results/<task_id>/download", methods=["GET"])
    def api_download_package(task_id):
        """下载结果包。"""
        result = package_results(task_id)
        if result.package_path and os.path.exists(result.package_path):
            return send_file(result.package_path, as_attachment=True)
        return jsonify({"error": "结果包不存在"}), 404


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="VLM 评测结果输出")
    parser.add_argument("--task-id", required=True, help="任务 ID")
    parser.add_argument("--results-dir", default="./results", help="结果目录")
    parser.add_argument("--package", action="store_true", help="打包结果")
    parser.add_argument("--send-ssh", action="store_true", help="通过 SSH 发送")
    parser.add_argument("--host", help="远程主机 IP")
    parser.add_argument("--username", default="", help="SSH 用户名")
    parser.add_argument("--password", default="", help="SSH 密码")
    
    args = parser.parse_args()
    
    if args.package:
        result = package_results(args.task_id, args.results_dir)
        print(json.dumps(asdict(result), ensure_ascii=False, indent=2, default=str))
        
        if args.send_ssh and args.host:
            send_result = send_results_ssh(
                result=result,
                host=args.host,
                username=args.username,
                password=args.password,
            )
            print(json.dumps(send_result, ensure_ascii=False, indent=2))
    else:
        summary = get_result_summary(args.task_id, args.results_dir)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
