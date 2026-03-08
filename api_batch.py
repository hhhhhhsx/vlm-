#!/usr/bin/env python3
"""批量任务调度 API - 创建、查询、控制批量任务。"""
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime
from typing import Dict, Any, List, Optional

# 确保项目根目录在 sys.path
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from modules.batch_queue import BatchQueue, generate_batch_id, list_batch_queues
from modules.storage_calculator import generate_execution_plan, get_bags_sizes
from api_storage import query_remote_space, cleanup_remote_data
from api_input import create_eval_task, deploy_bags_if_needed, check_remote_path
from api_output import get_task_status, get_inference_progress, run_postprocess
from modules.ssh_executor import SSHExecutor

logger = logging.getLogger("vlm_eval_pipeline")

# 全局执行器线程管理
_executor_threads: Dict[str, threading.Thread] = {}
_executor_stop_flags: Dict[str, bool] = {}

_QUERYABLE_TASK_STATUSES = {"created", "inferencing", "running", "processing", "completed", "done", "failed"}


def _query_available_space_fast(ssh_config: Dict, pipeline_config: Dict, fallback_gb: float = 100.0) -> float:
    if not ssh_config:
        return fallback_gb
    try:
        quick_cfg = dict(ssh_config)
        quick_cfg["timeout"] = min(int(quick_cfg.get("timeout", 30)), 8)
        ssh = SSHExecutor(**quick_cfg)
        ssh.connect()
        remote_cfg = (pipeline_config or {}).get("remote", {})
        remote_data_root = remote_cfg.get("data_root", "/opt/update/vlm_bag")
        space_info = query_remote_space(ssh, remote_data_root)
        ssh.close()
        return float(space_info.get("available_gb", fallback_gb))
    except Exception as e:
        logger.warning("快速查询域控空间失败，使用默认值 %.1fGB: %s", fallback_gb, e)
        return fallback_gb


def create_batch_queue(
    llm_engine: str,
    vit_engine: str,
    bags: List[str],
    prompts: List[Dict[str, str]],
    llm_engines: List[str] = None,
    vit_engines: List[str] = None,
    img_input: str = "stitching",
    batch_strategy: str = "by_space",
    bags_per_batch: int = 10,
    reserve_space_gb: float = 5.0,
    auto_cleanup: bool = True,
    auto_postprocess: bool = False,
    ssh_config: Dict = None,
    pipeline_config: Dict = None,
) -> Dict[str, Any]:
    """创建批量任务队列。
    
    Args:
        llm_engine: LLM 引擎名
        vit_engine: VIT 引擎名
        bags: Bag 路径列表
        prompts: 提示词列表 [{"key": "xl_0225", "type": "xl", "text": "..."}, ...]
        batch_strategy: 分批策略 "by_space" 或 "by_count"
        bags_per_batch: 每批数量（by_count 模式）
        reserve_space_gb: 预留空间（by_space 模式），默认 5GB
        auto_cleanup: 是否自动清理已完成批次的数据
        ssh_config: SSH 配置
        pipeline_config: 管道配置
    
    Returns:
        { batch_id, total_tasks, execution_plan, stats }
    """
    available_gb = 100.0
    if batch_strategy == "by_space":
        logger.info("创建批量任务时跳过实时空间探测，使用默认可用空间 %.1fGB 进行快速建队", available_gb)
    
    llm_engines = llm_engines or ([llm_engine] if llm_engine else [])
    vit_engines = vit_engines or ([vit_engine] if vit_engine else [])
    model_combos = [(l, v) for l in llm_engines for v in vit_engines]
    if not model_combos:
        raise ValueError("至少需要选择一个 LLM 和一个 VIT 引擎")

    execution_plan = []
    stats = None
    task_index = 0
    for combo_llm, combo_vit in model_combos:
        combo_plan, combo_stats = generate_execution_plan(
            bags=bags,
            prompts=prompts,
            available_gb=available_gb,
            batch_strategy=batch_strategy,
            bags_per_batch=bags_per_batch,
            reserve_gb=reserve_space_gb,
        )
        for item in combo_plan:
            item["task_index"] = task_index
            item["llm_engine"] = combo_llm
            item["vit_engine"] = combo_vit
            task_index += 1
        execution_plan.extend(combo_plan)
        if stats is None:
            stats = combo_stats

    stats = stats or {}
    stats["total_model_combos"] = len(model_combos)
    stats["total_tasks"] = len(execution_plan)
    
    # 创建队列
    batch_id = generate_batch_id()
    queue = BatchQueue(batch_id)
    queue.config = {
        "llm_engine": llm_engine,
        "vit_engine": vit_engine,
        "llm_engines": llm_engines,
        "vit_engines": vit_engines,
        "img_input": img_input,
        "bags": bags,
        "prompts": prompts,
        "batch_strategy": batch_strategy,
        "bags_per_batch": bags_per_batch,
        "reserve_space_gb": reserve_space_gb,
        "auto_cleanup": auto_cleanup,
        "auto_postprocess": auto_postprocess,
    }
    queue.execution_plan = execution_plan
    queue.total_tasks = len(execution_plan)
    queue.save()
    
    return {
        "batch_id": batch_id,
        "total_tasks": queue.total_tasks,
        "execution_plan": execution_plan,
        "stats": stats,
    }


def preview_batch_plan(
    bags: List[str],
    prompts: List[Dict[str, str]],
    llm_engines: List[str] = None,
    vit_engines: List[str] = None,
    img_input: str = "stitching",
    batch_strategy: str = "by_space",
    bags_per_batch: int = 10,
    reserve_space_gb: float = 5.0,
    ssh_config: Dict = None,
    pipeline_config: Dict = None,
) -> Dict[str, Any]:
    """预览分批方案（不创建队列）。"""
    # 查询域控空间
    available_gb = 100.0
    space_info = {}
    if ssh_config:
        try:
            ssh = SSHExecutor(**ssh_config)
            ssh.connect()
            remote_cfg = pipeline_config.get("remote", {})
            remote_data_root = remote_cfg.get("data_root", "/opt/update/vlm_bag")
            space_info = query_remote_space(ssh, remote_data_root)
            available_gb = space_info.get("available_gb", 100.0)
            ssh.close()
        except Exception as e:
            logger.warning("查询域控空间失败: %s", e)
    
    llm_engines = llm_engines or []
    vit_engines = vit_engines or []
    model_combos = [(l, v) for l in llm_engines for v in vit_engines] if llm_engines and vit_engines else [("", "")]

    execution_plan = []
    stats = None
    task_index = 0
    for combo_llm, combo_vit in model_combos:
        combo_plan, combo_stats = generate_execution_plan(
            bags=bags,
            prompts=prompts,
            available_gb=available_gb,
            batch_strategy=batch_strategy,
            bags_per_batch=bags_per_batch,
            reserve_gb=reserve_space_gb,
        )
        for item in combo_plan:
            item["task_index"] = task_index
            item["llm_engine"] = combo_llm
            item["vit_engine"] = combo_vit
            task_index += 1
        execution_plan.extend(combo_plan)
        if stats is None:
            stats = combo_stats

    stats = stats or {}
    combo_count = len(llm_engines) * len(vit_engines) if llm_engines and vit_engines else 1
    stats["total_model_combos"] = combo_count
    stats["total_tasks"] = len(execution_plan)
    
    # 简化执行计划用于预览
    simplified_plan = []
    for task in execution_plan:
        simplified_plan.append({
            "task_index": task["task_index"],
            "batch_index": task["batch_index"],
            "prompt_key": task["prompt_key"],
            "llm_engine": task.get("llm_engine"),
            "vit_engine": task.get("vit_engine"),
            "img_input": img_input,
            "bags_count": task["bags_count"],
        })
    
    return {
        "execution_plan": simplified_plan,
        "stats": stats,
        "space_info": space_info,
    }


def start_batch_execution(
    batch_id: str,
    ssh_config: Dict,
    pipeline_config: Dict,
) -> Dict[str, Any]:
    """启动批量任务执行（后台线程）。"""
    queue = BatchQueue.load(batch_id)
    if not queue:
        return {"success": False, "error": f"队列不存在: {batch_id}"}
    
    if queue.status == "running":
        running_thread = _executor_threads.get(batch_id)
        if running_thread and running_thread.is_alive():
            return {"success": False, "error": "队列已在运行中"}
        if queue.is_finished():
            return {"success": False, "error": "队列已完成，无法重启"}
    
    # 设置停止标志
    _executor_stop_flags[batch_id] = False
    
    # 启动后台线程
    thread = threading.Thread(
        target=_execute_batch_queue,
        args=(batch_id, ssh_config, pipeline_config),
        daemon=True,
    )
    thread.start()
    _executor_threads[batch_id] = thread
    
    queue.status = "running"
    queue.save()
    
    return {"success": True, "message": f"批量任务 {batch_id} 已启动"}


def _execute_batch_queue(batch_id: str, ssh_config: Dict, pipeline_config: Dict):
    """后台执行批量队列（在独立线程中运行）。"""
    # 等待队列文件完全保存（避免竞态条件）
    queue = None
    for _ in range(5):
        try:
            queue = BatchQueue.load(batch_id)
            if queue:
                break
        except Exception as e:
            logger.warning("加载队列失败，重试中: %s", e)
        time.sleep(0.5)
    
    if not queue:
        logger.error("无法加载批量队列: %s", batch_id)
        return
    
    remote_cfg = pipeline_config.get("remote", {})
    remote_data_root = remote_cfg.get("data_root", "/opt/update/vlm_bag")
    
    logger.info("开始执行批量队列: %s, 共 %d 个任务", batch_id, queue.total_tasks)
    
    try:
        while not queue.is_finished():
            # 检查停止标志
            if _executor_stop_flags.get(batch_id, False):
                queue.status = "paused"
                queue.save()
                logger.info("批量队列已暂停: %s", batch_id)
                return
            
            # 重新加载队列状态（可能被外部修改）
            queue = BatchQueue.load(batch_id)
            if queue.status in ["cancelled", "paused"]:
                logger.info("批量队列状态变更: %s -> %s", batch_id, queue.status)
                return
            
            # 获取当前任务
            task = queue.get_current_task()
            if not task:
                break
            
            logger.info("执行子任务 %d/%d: %s + %d bags",
                       task["task_index"] + 1, queue.total_tasks,
                       task["prompt_key"], task["bags_count"])
            
            try:
                # 阶段1: 数据传输
                task["stage"] = "transfer"
                queue.save()
                
                # 创建并执行单个评测任务
                create_kwargs = {
                    "llm_engine": task.get("llm_engine") or queue.config["llm_engine"],
                    "vit_engine": task.get("vit_engine") or queue.config["vit_engine"],
                    "data_paths": task["bags"],
                    "prompt_type": task["prompt_type"],
                    "prompt_text": task["prompt_text"],
                    "prompt_key": task["prompt_key"],
                    "img_input": queue.config.get("img_input", "stitching"),
                    "pipeline_config": pipeline_config,
                    "ssh_config": ssh_config,
                    "send_to_host": True,
                    "trigger_task": True,
                }
                try:
                    result = create_eval_task(**create_kwargs)
                except TypeError as e:
                    if "img_input" not in str(e):
                        raise
                    create_kwargs.pop("img_input", None)
                    result = create_eval_task(**create_kwargs)

                if result.get("error"):
                    raise RuntimeError(f"创建子任务失败: {result.get('error')}")
                gate_check = _validate_transfer_gate(
                    result=result,
                    local_bag_paths=task["bags"],
                    ssh_config=ssh_config,
                    remote_data_root=remote_data_root,
                )
                if not gate_check["ok"]:
                    raise RuntimeError(gate_check["error"])
                task_id = result.get("task_id", "")
                if not task_id:
                    raise RuntimeError("创建子任务失败: 未返回 task_id")
                if not result.get("triggered", False):
                    raise RuntimeError("创建子任务失败: 未成功触发推理")

                queryable_status = _wait_for_task_queryable(task_id, batch_id)
                if queryable_status == "not_found":
                    raise RuntimeError("创建子任务失败: 触发后状态连续未找到")
                if queryable_status == "timeout":
                    raise RuntimeError("创建子任务失败: 触发后状态查询超时")

                queue.mark_task_started(task_id)
                
                # 阶段2: 模型推理
                task["stage"] = "inference"
                queue.save()
                
                # 等待任务完成
                final_status = _wait_for_task_completion(task_id, ssh_config, pipeline_config, batch_id)
                if _executor_stop_flags.get(batch_id, False):
                    queue.status = "paused"
                    queue.save()
                    logger.info("批量队列已暂停: %s", batch_id)
                    return
                
                # 阶段3: 结果处理
                task["stage"] = "process"
                queue.save()
                
                # 检查任务结果
                status = final_status if final_status in ["completed", "done", "failed", "inference_done"] else get_task_status(task_id)
                success = status in ["completed", "done", "inference_done"]
                if success:
                    queue.mark_task_completed(success=True)
                    if queue.config.get("auto_postprocess", False):
                        _run_postprocess_async(task_id, ssh_config, pipeline_config)
                else:
                    error_msg = {
                        "timeout": "子任务执行超时",
                        "not_found": "子任务状态丢失（连续未找到）",
                        "failed": "子任务执行失败",
                    }.get(final_status, f"子任务未完成，状态: {status}")
                    queue.mark_task_completed(success=False, error=error_msg)
                
                # 自动清理
                if success and queue.config.get("auto_cleanup", True):
                    _cleanup_batch_data(task["bags"], ssh_config, remote_data_root)
                
            except Exception as e:
                logger.error("子任务执行失败: %s", e)
                queue.mark_task_completed(success=False, error=str(e))
            
            # 短暂延迟，避免过于频繁
            time.sleep(2)
        
        # 全部完成
        queue = BatchQueue.load(batch_id)
        if queue.failed_tasks > 0:
            queue.status = "failed"
            queue.error = f"批量任务执行结束，失败 {queue.failed_tasks}/{queue.total_tasks}"
        else:
            queue.status = "completed"
            queue.error = None
        queue.save()
        logger.info("批量队列执行完成: %s", batch_id)
        
    except Exception as e:
        logger.error("批量队列执行异常: %s - %s", batch_id, e)
        queue = BatchQueue.load(batch_id)
        queue.status = "failed"
        queue.error = str(e)
        queue.save()


def _validate_transfer_gate(
    result: Dict[str, Any],
    local_bag_paths: List[str],
    ssh_config: Dict,
    remote_data_root: str,
) -> Dict[str, Any]:
    task_id = result.get("task_id", "")
    if not task_id:
        return {"ok": False, "error": "创建子任务失败: 未返回 task_id"}
    if not result.get("triggered", False):
        return {"ok": False, "error": "创建子任务失败: 未成功触发推理"}

    deploy_info = (result.get("deploy") or {}).get("bags") or {}
    expected_count = len(local_bag_paths)
    uploaded_count = int(deploy_info.get("uploaded", 0) or 0)
    existing_count = int(deploy_info.get("existing", 0) or 0)
    available_count = uploaded_count + existing_count
    if available_count < expected_count:
        return {
            "ok": False,
            "error": f"Bag 传输校验失败: 期望 {expected_count}，实际可用 {available_count}",
        }

    missing_remote_bags = _find_missing_remote_bags(local_bag_paths, ssh_config, remote_data_root)
    if missing_remote_bags:
        return {
            "ok": False,
            "error": f"Bag 可用性校验失败，域控缺失: {', '.join(missing_remote_bags)}",
        }

    return {"ok": True}


def _find_missing_remote_bags(local_bag_paths: List[str], ssh_config: Dict, remote_data_root: str) -> List[str]:
    missing = []
    ssh = SSHExecutor(**ssh_config)
    ssh.connect()
    try:
        for local_path in local_bag_paths:
            bag_name = os.path.basename(local_path)
            remote_path = f"{remote_data_root}/{bag_name}"
            if not check_remote_path(ssh, remote_path):
                missing.append(bag_name)
    finally:
        ssh.close()
    return missing


def _wait_for_task_queryable(
    task_id: str,
    batch_id: str,
    timeout: int = 120,
    poll_interval: int = 5,
):
    start_time = time.time()
    not_found_count = 0

    while True:
        if _executor_stop_flags.get(batch_id, False):
            return "stopped"
        if time.time() - start_time > timeout:
            logger.warning("任务触发后状态查询超时: %s", task_id)
            return "timeout"

        status = get_task_status(task_id)
        if status in _QUERYABLE_TASK_STATUSES:
            return status
        if status == "not_found":
            not_found_count += 1
            if not_found_count >= 6:
                logger.warning("任务触发后状态连续未找到: %s", task_id)
                return "not_found"
        else:
            not_found_count = 0
        time.sleep(poll_interval)


def _wait_for_task_completion(
    task_id: str,
    ssh_config: Dict,
    pipeline_config: Dict,
    batch_id: str,
    timeout: int = 7200,  # 2小时超时
    poll_interval: int = 10,
):
    """等待单个任务完成。"""
    start_time = time.time()
    not_found_count = 0
    
    while True:
        # 检查停止标志
        if _executor_stop_flags.get(batch_id, False):
            return "stopped"
        
        # 检查超时
        if time.time() - start_time > timeout:
            logger.warning("任务超时: %s", task_id)
            return "timeout"
        
        # 查询状态
        status = get_task_status(task_id)
        if status == "not_found":
            not_found_count += 1
            if not_found_count >= 6:
                logger.warning("任务状态连续未找到: %s", task_id)
                return "not_found"
        else:
            not_found_count = 0

        if status in ["inferencing", "running", "created", "processing"]:
            progress = get_inference_progress(task_id, ssh_config, pipeline_config, log_lines=20)
            if progress.get("result_exists"):
                logger.info("检测到推理结果已落地，判定推理完成: %s", task_id)
                return "inference_done"
        
        if status in ["completed", "done", "failed"]:
            logger.info("任务完成: %s -> %s", task_id, status)
            return status
        
        time.sleep(poll_interval)


def _cleanup_batch_data(bags: List[str], ssh_config: Dict, remote_data_root: str):
    """清理批次数据。"""
    try:
        ssh = SSHExecutor(**ssh_config)
        ssh.connect()
        
        paths = [f"{remote_data_root}/{os.path.basename(bag)}" for bag in bags]
        result = cleanup_remote_data(ssh, paths, dry_run=False)
        
        if result["deleted_count"] > 0:
            logger.info("已清理 %d 个 Bag，释放 %.2f GB",
                       result["deleted_count"], result["freed_space_gb"])
        
        ssh.close()
    except Exception as e:
        logger.warning("清理数据失败: %s", e)


def _run_postprocess_async(task_id: str, ssh_config: Dict, pipeline_config: Dict):
    def _job():
        try:
            run_postprocess(
                task_id=task_id,
                ssh_config=ssh_config,
                pipeline_config=pipeline_config,
                run_bag_stats=False,
            )
        except Exception as e:
            logger.warning("自动后处理失败: %s - %s", task_id, e)
    threading.Thread(target=_job, daemon=True).start()


def control_batch_queue(batch_id: str, action: str) -> Dict[str, Any]:
    """控制批量任务（暂停/继续/取消）。
    
    Args:
        batch_id: 批量任务 ID
        action: "pause" | "resume" | "cancel"
    
    Returns:
        { success, message }
    """
    queue = BatchQueue.load(batch_id)
    if not queue:
        return {"success": False, "error": f"队列不存在: {batch_id}"}
    
    if action == "pause":
        _executor_stop_flags[batch_id] = True
        queue.status = "paused"
        queue.save()
        return {"success": True, "message": "批量任务已暂停"}
    
    elif action == "resume":
        if queue.status != "paused":
            return {"success": False, "error": "只能恢复已暂停的任务"}
        # 需要重新启动执行线程（在 API 层调用 start_batch_execution）
        return {"success": True, "message": "请调用 start 接口恢复执行", "need_restart": True}
    
    elif action == "cancel":
        _executor_stop_flags[batch_id] = True
        queue.status = "cancelled"
        queue.save()
        return {"success": True, "message": "批量任务已取消"}
    
    else:
        return {"success": False, "error": f"未知操作: {action}"}


def get_batch_status(batch_id: str) -> Dict[str, Any]:
    """获取批量任务详细状态。
    
    注意：为减少数据传输量，execution_plan 中的 bags 列表被简化为仅包含数量。
    """
    queue = BatchQueue.load(batch_id)
    if not queue:
        return {"error": f"队列不存在: {batch_id}"}
    
    data = queue.to_dict()
    
    # 简化执行计划，移除完整的 bags 列表以减少数据量
    simplified_plan = []
    for task in data.get("execution_plan", []):
        simplified_task = {
            "task_index": task.get("task_index"),
            "batch_index": task.get("batch_index"),
            "prompt_key": task.get("prompt_key"),
            "prompt_type": task.get("prompt_type"),
            "llm_engine": task.get("llm_engine"),
            "vit_engine": task.get("vit_engine"),
            "img_input": queue.config.get("img_input", "stitching"),
            "bags_count": task.get("bags_count"),
            "status": task.get("status", "pending"),
            "stage": task.get("stage"),
            "task_id": task.get("task_id"),
            "started_at": task.get("started_at"),
            "finished_at": task.get("finished_at"),
            "error": task.get("error"),
        }
        simplified_plan.append(simplified_task)
    
    data["execution_plan"] = simplified_plan
    
    # 同样简化 config 中的 bags 列表
    if "config" in data and "bags" in data["config"]:
        data["config"]["bags_count"] = len(data["config"]["bags"])
        del data["config"]["bags"]
    if "config" in data and "prompts" in data["config"]:
        data["config"]["prompts_count"] = len(data["config"]["prompts"])
        del data["config"]["prompts"]
    
    return data


def get_batch_progress(batch_id: str) -> Dict[str, Any]:
    """获取批量任务进度。"""
    queue = BatchQueue.load(batch_id)
    if not queue:
        return {"error": f"队列不存在: {batch_id}"}
    
    return queue.get_progress()
