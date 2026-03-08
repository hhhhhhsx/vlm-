#!/usr/bin/env python3
"""RosBag 图片提取 API 模块。

提供 rosbag 文件中视频帧提取功能的后端逻辑。
"""
import json
import logging
import os
from datetime import datetime
from typing import Dict, Any, Optional

logger = logging.getLogger("vlm_eval_pipeline")


def _save_extract_state(
    task_id: str,
    state: str,
    mode: str,
    input_path: str,
    output_dir: str,
    results_dir: str = "./results",
    error: Optional[str] = None,
):
    """保存提取任务状态到 state.json 文件。"""
    task_dir = os.path.join(results_dir, task_id)
    os.makedirs(task_dir, exist_ok=True)
    
    state_file = os.path.join(task_dir, "state.json")
    state_data = {
        "task_id": task_id,
        "task_type": "rosbag_extract",
        "state": state,
        "mode": mode,
        "input_path": input_path,
        "output_dir": output_dir,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "error": error,
    }
    
    # 如果已存在，只更新部分字段
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                existing = json.load(f)
            state_data["created_at"] = existing.get("created_at", state_data["created_at"])
        except Exception:
            pass
    
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f, ensure_ascii=False, indent=2)
    
    logger.info("提取任务状态已保存: %s -> %s", task_id, state)


def create_extract_task(
    mode: str,
    path: str,
    ssh_config: Dict,
    pipeline_config: Dict,
    results_dir: str = "./results",
) -> Dict[str, Any]:
    """创建 RosBag 图片提取任务。
    
    Args:
        mode: 提取模式 ("single" 或 "batch")
        path: bag 文件或目录路径
        ssh_config: SSH 配置
        pipeline_config: 管道配置
        results_dir: 结果目录
    
    Returns:
        dict: {"task_id": str, "success": bool, "message": str}
    """
    from modules.ssh_executor import SSHExecutor
    
    # 生成任务 ID
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    task_id = f"rosbag_extract_{timestamp}"
    
    # 获取配置
    extract_cfg = pipeline_config.get("rosbag_extract", {})
    script_path = extract_cfg.get("script_path", "/home/im/vlm_eval_ubuntu/exact_bag_png_mutil_process_slave01.py")
    output_dir = extract_cfg.get("output_dir", "/VLM/03_png")
    threads = extract_cfg.get("threads", 8)
    use_lidar_timestamp = extract_cfg.get("use_lidar_timestamp", True)
    lidar_topic = extract_cfg.get("lidar_topic", "/sensor/lidar_ml/multi_scan")
    work_dir = extract_cfg.get("work_dir", "/home/im/vlm_eval_ubuntu")
    
    # 保存初始状态
    _save_extract_state(task_id, "created", mode, path, output_dir, results_dir)
    
    ssh = None
    try:
        ssh = SSHExecutor(
            host=ssh_config["host"],
            port=ssh_config.get("port", 22),
            username=ssh_config["username"],
            password=ssh_config["password"],
            timeout=ssh_config.get("timeout", 30),
        )
        ssh.connect()
        
        # 确保日志目录存在
        ssh.execute(f'mkdir -p "{work_dir}/logs"', realtime_output=False)
        
        # 构建命令
        lidar_flag = "--use-lidar-timestamp" if use_lidar_timestamp else ""
        lidar_topic_arg = f'--lidar-topic "{lidar_topic}"' if use_lidar_timestamp else ""
        
        cmd = (
            f'cd "{work_dir}" && '
            f'nohup python3 "{script_path}" '
            f'--mode {mode} '
            f'--path "{path}" '
            f'--save-dir "{output_dir}" '
            f'--threads {threads} '
            f'{lidar_flag} '
            f'{lidar_topic_arg} '
            f'> logs/{task_id}.log 2>&1 &'
        )
        
        logger.info("执行提取命令: %s", cmd)
        ssh.execute(cmd, realtime_output=False)
        
        # 更新状态为运行中
        _save_extract_state(task_id, "running", mode, path, output_dir, results_dir)
        
        ssh.close()
        ssh = None
        
        return {
            "task_id": task_id,
            "success": True,
            "message": f"提取任务 {task_id} 已启动",
        }
    
    except Exception as e:
        logger.error("创建提取任务失败: %s", e)
        _save_extract_state(task_id, "failed", mode, path, output_dir, results_dir, error=str(e))
        return {
            "task_id": task_id,
            "success": False,
            "message": f"创建任务失败: {e}",
            "error": str(e),
        }
    finally:
        if ssh:
            ssh.close()


def get_extract_progress(
    task_id: str,
    ssh_config: Dict,
    pipeline_config: Dict,
    results_dir: str = "./results",
    log_lines: int = 100,
) -> Dict[str, Any]:
    """获取提取任务进度。
    
    Args:
        task_id: 任务 ID
        ssh_config: SSH 配置
        pipeline_config: 管道配置
        results_dir: 结果目录
        log_lines: 读取日志尾部行数
    
    Returns:
        dict: {"running": bool, "log_tail": str, "progress": str, "status": str}
    """
    from modules.ssh_executor import SSHExecutor
    import re
    
    extract_cfg = pipeline_config.get("rosbag_extract", {})
    work_dir = extract_cfg.get("work_dir", "/home/im/vlm_eval_ubuntu")
    log_file = f"{work_dir}/logs/{task_id}.log"
    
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
        
        # 检查进程是否在运行
        _, ps_out, _ = ssh.execute(
            f'ps aux | grep -E "python.*exact_bag_png.*{task_id}" | grep -v grep || echo "NOT_RUNNING"',
            realtime_output=False,
        )
        running = "NOT_RUNNING" not in ps_out and "exact_bag_png" in ps_out
        
        # 如果没有匹配到具体task_id，尝试更宽泛的匹配
        if not running:
            _, ps_out2, _ = ssh.execute(
                f'ps aux | grep -E "exact_bag_png_mutil_process" | grep -v grep || echo "NOT_RUNNING"',
                realtime_output=False,
            )
            running = "NOT_RUNNING" not in ps_out2 and "exact_bag_png" in ps_out2
        
        # 读取日志
        _, log_out, _ = ssh.execute(
            f'test -f "{log_file}" && tail -{log_lines} "{log_file}" || echo "[日志文件尚未生成]"',
            realtime_output=False,
        )
        
        # 解析进度信息
        progress_info = ""
        lines = log_out.strip().split("\n")
        for line in reversed(lines):
            # 匹配 "进度：X/Y" 或 "Processing bag X/Y"
            m = re.search(r'(\d+)\s*/\s*(\d+)', line)
            if m:
                progress_info = f"{m.group(1)}/{m.group(2)}"
                break
            # 匹配 bag 处理信息
            if "开始处理" in line or "Processing" in line or "完成处理" in line:
                progress_info = line.strip()[-100:]
                break
        
        # 检查是否完成
        completed = False
        for line in reversed(lines[-20:]):
            if "批量处理完成" in line or "总计保存PNG帧" in line:
                completed = True
                break
        
        # 更新本地状态
        if completed and not running:
            _save_extract_state(
                task_id, "completed", "", "", "",
                results_dir=results_dir
            )
            status = "completed"
        elif running:
            status = "running"
        else:
            # 检查是否有错误
            has_error = any("❌" in line or "错误" in line or "Error" in line for line in lines[-10:])
            status = "failed" if has_error else "unknown"
        
        ssh.close()
        ssh = None
        
        return {
            "task_id": task_id,
            "running": running,
            "log_tail": log_out.strip(),
            "progress": progress_info,
            "status": status,
        }
    
    except Exception as e:
        logger.error("[extract_progress] SSH 连接失败: %s", e)
        return {
            "task_id": task_id,
            "running": False,
            "log_tail": f"[无法连接服务器: {e}]",
            "progress": "",
            "status": "error",
            "error": str(e),
        }
    finally:
        if ssh:
            ssh.close()


def stop_extract_task(
    task_id: str,
    ssh_config: Dict,
    pipeline_config: Dict,
    results_dir: str = "./results",
) -> Dict[str, Any]:
    """停止正在运行的提取任务。
    
    Args:
        task_id: 任务 ID
        ssh_config: SSH 配置
        pipeline_config: 管道配置
        results_dir: 结果目录
    
    Returns:
        dict: {"success": bool, "message": str}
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
        
        # 查找进程 PID
        _, ps_out, _ = ssh.execute(
            f'ps aux | grep -E "exact_bag_png_mutil_process" | grep -v grep | awk \'{{print $2}}\'',
            realtime_output=False,
        )
        
        pids = [p.strip() for p in ps_out.strip().split('\n') if p.strip().isdigit()]
        
        if not pids:
            return {
                "success": False,
                "message": "未找到运行中的提取进程",
            }
        
        # 终止进程
        for pid in pids:
            ssh.execute(f'kill -9 {pid}', realtime_output=False)
            logger.info("已终止进程 PID=%s", pid)
        
        # 更新状态
        state_file = os.path.join(results_dir, task_id, "state.json")
        if os.path.exists(state_file):
            try:
                with open(state_file, "r", encoding="utf-8") as f:
                    sd = json.load(f)
                sd["state"] = "stopped"
                sd["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                with open(state_file, "w", encoding="utf-8") as f:
                    json.dump(sd, f, ensure_ascii=False, indent=2)
            except Exception as e:
                logger.warning("更新 state.json 失败: %s", e)
        
        ssh.close()
        ssh = None
        
        return {
            "success": True,
            "message": f"已停止 {len(pids)} 个提取进程",
            "killed_pids": pids,
        }
    
    except Exception as e:
        logger.error("[stop_extract] 停止任务失败: %s", e)
        return {
            "success": False,
            "message": f"停止任务失败: {e}",
            "error": str(e),
        }
    finally:
        if ssh:
            ssh.close()
