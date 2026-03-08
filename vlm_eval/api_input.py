#!/usr/bin/env python3
"""配置输入接口 - 供 API 服务器调用。

功能:
  - 检查域控制器是否已有所选模型引擎和数据集
  - 如缺失则从上位机自动传输到域控制器
  - 生成评测配置文件并上传
  - 触发域控制器执行推理任务

命名规范:
  - 配置文件: sample_{llm版本}_{提示词版本}_{时间戳}.json
  - 结果目录: results/sample_{llm版本}_{提示词版本}_{时间戳}/
"""
import json
import logging
import os
import sys
from datetime import datetime
from typing import Optional, List, Dict, Any

# 确保项目根目录在 sys.path
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from modules.ssh_executor import SSHExecutor

logger = logging.getLogger("vlm_eval_pipeline")


def _save_task_state(task_id: str, result: Dict[str, Any], state: str, results_dir: str = "./results"):
    """保存任务状态到 state.json 文件。
    
    Args:
        task_id: 任务 ID
        result: 任务创建结果
        state: 状态 (created/inferencing/processing/completed/failed)
        results_dir: 结果目录
    """
    task_dir = os.path.join(results_dir, task_id)
    os.makedirs(task_dir, exist_ok=True)
    
    state_file = os.path.join(task_dir, "state.json")
    state_data = {
        "task_id": task_id,
        "state": state,
        "created_at": result.get("timestamp", datetime.now().strftime("%Y%m%d_%H%M%S")),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "llm_engine": result.get("llm_engine", ""),
        "vit_engine": result.get("vit_engine", ""),
        "prompt_type": result.get("prompt_type", ""),
        "prompt_key": result.get("prompt_key", ""),
        "bag_count": result.get("bag_count", 0),
        "triggered": result.get("triggered", False),
        "error": result.get("error"),
    }
    
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f, ensure_ascii=False, indent=2)
    
    logger.info("任务状态已保存: %s -> %s", task_id, state)


def generate_task_id(llm_engine: str, prompt_type: str) -> tuple:
    """生成任务 ID 和时间戳。
    
    命名格式: sample_{llm版本}_{提示词版本}_{时间戳}
    例如: sample_fp16_xl_20260228_155358

    Args:
        llm_engine: LLM 引擎名 (如 llm_fp16_engine)
        prompt_type: 提示词类型 (xl/lrb)

    Returns:
        tuple: (task_id, timestamp)
    """
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    # 从引擎名提取版本: llm_fp16_engine -> fp16
    llm_version = llm_engine.replace("llm_", "").replace("_engine", "") if llm_engine else "unknown"
    task_id = f"sample_{llm_version}_{prompt_type}_{timestamp}"
    return task_id, timestamp


def check_remote_path(ssh: SSHExecutor, remote_path: str) -> bool:
    """检查域控制器上某个路径是否存在。"""
    exit_code, stdout, _ = ssh.execute(
        f'test -d "{remote_path}" && echo "EXISTS" || echo "NOT_FOUND"',
        realtime_output=False,
    )
    return "EXISTS" in stdout


def deploy_engines_if_needed(
    ssh: SSHExecutor,
    llm_engine: str,
    vit_engine: str,
    local_model_base: str,
    remote_model_base: str,
) -> Dict[str, Any]:
    """检查域控制器是否已有 LLM/VIT 引擎，缺失则上传。

    Args:
        ssh: 已连接的 SSHExecutor 实例
        llm_engine: LLM 引擎目录名 (如 llm_fp8_engine)
        vit_engine: VIT 引擎目录名 (如 vit_fp8_engine)
        local_model_base: 上位机引擎根目录 (如 /home/im/vlm_eval_ubuntu/modules/vlm_model)
        remote_model_base: 域控引擎根目录 (如 /opt/m0/VLM_MODEL/vlm_model)

    Returns:
        dict: {"llm": {"exists": bool, "uploaded": bool, "path": str},
               "vit": {"exists": bool, "uploaded": bool, "path": str}}
    """
    result = {"llm": {}, "vit": {}}

    for key, engine_name in [("llm", llm_engine), ("vit", vit_engine)]:
        remote_path = f"{remote_model_base}/{engine_name}"
        local_path = f"{local_model_base}/{engine_name}"
        exists = check_remote_path(ssh, remote_path)

        if exists:
            logger.info("引擎已存在于域控: %s", remote_path)
            result[key] = {
                "exists": True,
                "uploaded": False,
                "path": remote_path,
            }
        else:
            logger.info("引擎不存在于域控，开始上传: %s -> %s", local_path, remote_path)
            if not os.path.isdir(local_path):
                raise FileNotFoundError(
                    f"上位机引擎目录不存在: {local_path}"
                )
            file_count, total_bytes = ssh.upload_directory(local_path, remote_path)
            logger.info(
                "引擎上传完成: %s (%d 文件, %.1f MB)",
                engine_name, file_count, total_bytes / 1048576,
            )
            result[key] = {
                "exists": False,
                "uploaded": True,
                "path": remote_path,
                "file_count": file_count,
                "total_bytes": total_bytes,
            }

    return result


def deploy_bags_if_needed(
    ssh: SSHExecutor,
    local_bag_paths: List[str],
    remote_data_root: str,
) -> Dict[str, Any]:
    """检查域控制器是否已有所选 Bag，缺失则上传。

    每个 bag 的远程路径为 remote_data_root/{bag_name}。

    Args:
        ssh: 已连接的 SSHExecutor 实例
        local_bag_paths: 上位机上 bag 的完整路径列表
        remote_data_root: 域控数据集根目录

    Returns:
        dict: {"total": int, "existing": int, "uploaded": int,
               "remote_paths": [str], "details": [dict]}
    """
    existing_count = 0
    uploaded_count = 0
    remote_paths = []
    details = []

    for local_path in local_bag_paths:
        bag_name = os.path.basename(local_path)
        remote_path = f"{remote_data_root}/{bag_name}"
        exists = check_remote_path(ssh, remote_path)

        if exists:
            logger.info("Bag 已存在于域控: %s", remote_path)
            existing_count += 1
            remote_paths.append(remote_path)
            details.append({
                "bag": bag_name,
                "exists": True,
                "uploaded": False,
            })
        else:
            logger.info("Bag 不存在于域控，开始上传: %s -> %s", local_path, remote_path)
            if not os.path.isdir(local_path):
                logger.warning("上位机 Bag 目录不存在，跳过: %s", local_path)
                details.append({
                    "bag": bag_name,
                    "exists": False,
                    "uploaded": False,
                    "error": "上位机目录不存在",
                })
                continue
            file_count, total_bytes = ssh.upload_directory(local_path, remote_path)
            uploaded_count += 1
            remote_paths.append(remote_path)
            details.append({
                "bag": bag_name,
                "exists": False,
                "uploaded": True,
                "file_count": file_count,
                "total_bytes": total_bytes,
            })

    return {
        "total": len(local_bag_paths),
        "existing": existing_count,
        "uploaded": uploaded_count,
        "remote_paths": remote_paths,
        "details": details,
    }


def build_inference_config(
    task_id: str,
    llm_engine_path: str,
    vit_engine_path: str,
    remote_data_paths: List[str],
    prompt_text: str,
    prompt_type: str,
    pipeline_config: Dict,
    extra_fields: Optional[Dict] = None,
    prompt_key: str = None,
    max_tokens: int = 128,
    img_input: str = "stitching",
) -> Dict:
    """构建 vlm_eval.py 所需的推理配置 JSON。"""
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"[DEBUG] build_inference_config called: prompt_key={prompt_key}, prompt_text={prompt_text[:50] if prompt_text else None}...")
    
    inference_cfg = pipeline_config.get("inference", {})
    remote_cfg = pipeline_config.get("remote", {})
    prompts_cfg = pipeline_config.get("prompts", {})
    remote_work_dir = remote_cfg.get("work_dir", "/opt/m0/VLM_MODEL/vlm_eval")
    
    logger.info(f"[DEBUG] prompts_cfg keys: {list(prompts_cfg.keys())}")

    # 优先使用传入的 prompt_key 从配置中精确查找
    actual_prompt_text = None
    prompt_version = "custom"
    
    if prompt_key and prompt_key in prompts_cfg:
        # 按 key 精确匹配
        prompt_cfg = prompts_cfg[prompt_key]
        actual_prompt_text = prompt_cfg.get("text", "")
        prompt_version = prompt_key
        logger.info(f"[DEBUG] Found by prompt_key: {prompt_key}")
    elif prompt_text:
        # 使用传入的 prompt_text
        actual_prompt_text = prompt_text
        prompt_version = prompt_key if prompt_key else "custom"
        logger.info(f"[DEBUG] Using prompt_text directly")
    
    if not actual_prompt_text:
        # 回退：查找 type 匹配的提示词模板
        for pkey, pcfg in prompts_cfg.items():
            if pcfg.get("type") == prompt_type:
                actual_prompt_text = pcfg.get("text", "")
                prompt_version = pkey
                break
        if not actual_prompt_text:
            actual_prompt_text = "未找到对应提示词配置"
            prompt_version = "unknown"

    config = {
        "request_id": task_id,
        "prompt_version": prompt_version,
        "prompt": actual_prompt_text,
        "img_input": img_input,
        "max_tokens": max_tokens,
        "input_json": f"{remote_work_dir}/input_to_cpp.json",
        "output_json": f"{remote_work_dir}/result_{task_id}.json",
        "llm_engine_dir": llm_engine_path,
        "vit_engine_dir": vit_engine_path,
        "model_type": inference_cfg.get("model_type", "qwen3_vl"),
        "model_type_comment": "qwen2_vl or qwen3_vl",
        "libvlm_infer_path": inference_cfg.get(
            "libvlm_infer_path", "./build/examples/llm/libvlm_infer.so"
        ),
        "vlm_infer_test_path": inference_cfg.get(
            "vlm_infer_test_path", "./build/examples/llm/vlm_infer_test"
        ),
        "plugin_path": inference_cfg.get("plugin_path", "./build"),
        "enable_eagle": inference_cfg.get("enable_eagle", False),
        "data_paths": remote_data_paths,
    }

    if extra_fields:
        config.update(extra_fields)

    return config


def create_eval_task(
    llm_engine: str,
    vit_engine: str,
    data_paths: List[str],
    prompt_type: str = "xl",
    prompt_text: Optional[str] = None,
    prompt_key: Optional[str] = None,
    bag_level: bool = False,
    sample_interval: float = 1.0,
    sample_mode: str = "time",
    img_input: str = "stitching",
    timed_inference: bool = False,
    pipeline_config: Optional[Dict] = None,
    pipeline_config_path: str = "config/pipeline_config.yaml",
    ssh_config: Optional[Dict] = None,
    send_to_host: bool = True,
    trigger_task: bool = True,
) -> Dict[str, Any]:
    """一站式创建评测任务（同步版本）。"""
    # 调用流式版本，收集最终结果
    final_result = None
    for progress in create_eval_task_stream(
        llm_engine=llm_engine,
        vit_engine=vit_engine,
        data_paths=data_paths,
        prompt_type=prompt_type,
        prompt_text=prompt_text,
        prompt_key=prompt_key,
        bag_level=bag_level,
        sample_interval=sample_interval,
        sample_mode=sample_mode,
        img_input=img_input,
        timed_inference=timed_inference,
        pipeline_config=pipeline_config,
        pipeline_config_path=pipeline_config_path,
        ssh_config=ssh_config,
        send_to_host=send_to_host,
        trigger_task=trigger_task,
    ):
        final_result = progress
    return final_result.get("result", final_result) if final_result else {}


def create_eval_task_stream(
    llm_engine: str,
    vit_engine: str,
    data_paths: List[str],
    prompt_type: str = "xl",
    prompt_text: Optional[str] = None,
    prompt_key: Optional[str] = None,
    bag_level: bool = False,
    sample_interval: float = 1.0,
    sample_mode: str = "time",
    max_tokens: int = 128,
    img_input: str = "stitching",
    timed_inference: bool = False,
    pipeline_config: Optional[Dict] = None,
    pipeline_config_path: str = "config/pipeline_config.yaml",
    ssh_config: Optional[Dict] = None,
    send_to_host: bool = True,
    trigger_task: bool = True,
):
    """一站式创建评测任务（流式版本，yield 进度）。

    Yields:
        dict: {"step": str, "status": str, "message": str, "progress": float, ...}
              step: connect/llm/vit/bags/config/trigger/done/error
              status: start/progress/done/error
              progress: 0.0 ~ 1.0
    """
    import yaml

    # 加载配置
    if pipeline_config is None:
        with open(pipeline_config_path, "r", encoding="utf-8") as f:
            pipeline_config = yaml.safe_load(f)

    task_id, timestamp = generate_task_id(llm_engine, prompt_type)

    remote_cfg = pipeline_config.get("remote", {})
    modules_cfg = pipeline_config.get("modules", {})
    remote_work_dir = remote_cfg.get("work_dir", "/opt/m0/VLM_MODEL/vlm_eval")
    remote_model_base = remote_cfg.get("model_path", "/opt/m0/VLM_MODEL/vlm_model")
    remote_data_root = remote_cfg.get("data_root", "/opt/update/vlm_bag")
    local_model_base = modules_cfg.get("base_path", "")

    result = {
        "task_id": task_id,
        "timestamp": timestamp,
        "llm_engine": llm_engine,
        "vit_engine": vit_engine,
        "prompt_type": prompt_type,
        "prompt_key": prompt_key,
        "bag_count": len(data_paths),
        "deploy": {"engines": None, "bags": None},
        "config_uploaded": False,
        "triggered": False,
        "error": None,
    }

    yield {"step": "init", "status": "done", "message": f"任务 {task_id} 初始化完成", "progress": 0.05, "task_id": task_id}

    if not send_to_host or not ssh_config:
        # 仅生成本地配置，不部署
        remote_data_paths = [
            f"{remote_data_root}/{os.path.basename(p)}" for p in data_paths
        ]
        config_json = build_inference_config(
            task_id=task_id,
            llm_engine_path=f"{remote_model_base}/{llm_engine}",
            vit_engine_path=f"{remote_model_base}/{vit_engine}",
            remote_data_paths=remote_data_paths,
            prompt_text=prompt_text,
            prompt_type=prompt_type,
            pipeline_config=pipeline_config,
            prompt_key=prompt_key,
            max_tokens=max_tokens,
            img_input=img_input,
            extra_fields={
                "_task_id": task_id,
                "_prompt_type": prompt_type,
                "_bag_level": bag_level,
                "_sample_interval": sample_interval,
                "_sample_mode": sample_mode,
                "_timed_inference": timed_inference,
            },
        )
        os.makedirs("./configs", exist_ok=True)
        config_path = f"./configs/{task_id}.json"
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(config_json, f, ensure_ascii=False, indent=4)
        result["config_path"] = config_path
        yield {"step": "done", "status": "done", "message": "本地配置生成完成", "progress": 1.0, "result": result}
        return

    # ---- 连接域控制器 ----
    yield {"step": "connect", "status": "start", "message": f"正在连接域控制器 {ssh_config['host']}...", "progress": 0.1}
    try:
        ssh = SSHExecutor(
            host=ssh_config["host"],
            port=ssh_config.get("port", 22),
            username=ssh_config.get("username", "root"),
            password=ssh_config.get("password", ""),
            timeout=ssh_config.get("timeout", 30),
        )
        ssh.connect()
        yield {"step": "connect", "status": "done", "message": "域控制器连接成功", "progress": 0.15}
    except Exception as e:
        result["error"] = f"SSH 连接域控失败: {e}"
        yield {"step": "connect", "status": "error", "message": result["error"], "progress": 0.1, "result": result}
        return

    try:
        # ---- 步骤 1: 检查 LLM 引擎 ----
        yield {"step": "llm", "status": "start", "message": f"检查 LLM 引擎 {llm_engine}...", "progress": 0.2}
        llm_remote_path = f"{remote_model_base}/{llm_engine}"
        llm_local_path = f"{local_model_base}/{llm_engine}"
        llm_exists = check_remote_path(ssh, llm_remote_path)

        if llm_exists:
            yield {"step": "llm", "status": "done", "message": f"LLM 引擎已存在于域控", "progress": 0.25}
            llm_result = {"exists": True, "uploaded": False, "path": llm_remote_path}
        else:
            yield {"step": "llm", "status": "progress", "message": f"LLM 引擎不存在，正在上传...", "progress": 0.22}
            if not os.path.isdir(llm_local_path):
                raise FileNotFoundError(f"上位机引擎目录不存在: {llm_local_path}")
            file_count, total_bytes = ssh.upload_directory(llm_local_path, llm_remote_path)
            yield {"step": "llm", "status": "done", "message": f"LLM 引擎上传完成 ({file_count} 文件, {total_bytes/1048576:.1f}MB)", "progress": 0.3}
            llm_result = {"exists": False, "uploaded": True, "path": llm_remote_path, "file_count": file_count, "total_bytes": total_bytes}

        # ---- 步骤 2: 检查 VIT 引擎 ----
        yield {"step": "vit", "status": "start", "message": f"检查 VIT 引擎 {vit_engine}...", "progress": 0.35}
        vit_remote_path = f"{remote_model_base}/{vit_engine}"
        vit_local_path = f"{local_model_base}/{vit_engine}"
        vit_exists = check_remote_path(ssh, vit_remote_path)

        if vit_exists:
            yield {"step": "vit", "status": "done", "message": f"VIT 引擎已存在于域控", "progress": 0.4}
            vit_result = {"exists": True, "uploaded": False, "path": vit_remote_path}
        else:
            yield {"step": "vit", "status": "progress", "message": f"VIT 引擎不存在，正在上传...", "progress": 0.37}
            if not os.path.isdir(vit_local_path):
                raise FileNotFoundError(f"上位机引擎目录不存在: {vit_local_path}")
            file_count, total_bytes = ssh.upload_directory(vit_local_path, vit_remote_path)
            yield {"step": "vit", "status": "done", "message": f"VIT 引擎上传完成 ({file_count} 文件, {total_bytes/1048576:.1f}MB)", "progress": 0.45}
            vit_result = {"exists": False, "uploaded": True, "path": vit_remote_path, "file_count": file_count, "total_bytes": total_bytes}

        result["deploy"]["engines"] = {"llm": llm_result, "vit": vit_result}

        # ---- 步骤 3: 检查数据集 Bag ----
        yield {"step": "bags", "status": "start", "message": f"检查 {len(data_paths)} 个 Bag...", "progress": 0.5}
        existing_count = 0
        uploaded_count = 0
        remote_paths = []
        total_bags = len(data_paths)

        for i, local_path in enumerate(data_paths):
            bag_name = os.path.basename(local_path)
            remote_path = f"{remote_data_root}/{bag_name}"
            exists = check_remote_path(ssh, remote_path)
            # 计算当前 Bag 在整体进度中的基准位置
            bag_base_progress = 0.5 + 0.3 * i / total_bags
            bag_end_progress = 0.5 + 0.3 * (i + 1) / total_bags

            if exists:
                existing_count += 1
                remote_paths.append(remote_path)
                yield {"step": "bags", "status": "progress", "message": f"Bag {i+1}/{total_bags}: 已存在", "progress": bag_end_progress, "bag_index": i+1, "bag_total": total_bags}
            else:
                if not os.path.isdir(local_path):
                    raise FileNotFoundError(f"Bag 本地目录不存在: {local_path}")
                # 使用迭代器上传并实时返回进度
                yield {"step": "bags", "status": "progress", "message": f"Bag {i+1}/{total_bags}: 开始上传 {bag_name}...", "progress": bag_base_progress}
                for upload_progress in ssh.upload_directory_iter(local_path, remote_path):
                    # 在当前 Bag 的进度区间内插值
                    inner_progress = bag_base_progress + (bag_end_progress - bag_base_progress) * upload_progress["percent"] / 100
                    uploaded_mb = upload_progress["uploaded_bytes"] / 1048576
                    total_mb = upload_progress["total_bytes"] / 1048576
                    yield {
                        "step": "bags", 
                        "status": "progress", 
                        "message": f"Bag {i+1}/{total_bags}: {upload_progress['percent']}% ({uploaded_mb:.1f}/{total_mb:.1f} MB)", 
                        "progress": inner_progress,
                        "bag_index": i+1, 
                        "bag_total": total_bags,
                        "upload_percent": upload_progress["percent"],
                    }
                uploaded_count += 1
                remote_paths.append(remote_path)
                yield {"step": "bags", "status": "progress", "message": f"Bag {i+1}/{total_bags}: 上传完成", "progress": bag_end_progress}

        if len(remote_paths) != total_bags:
            raise RuntimeError(f"Bag 传输校验失败: 期望 {total_bags} 个，实际可用 {len(remote_paths)} 个")

        result["deploy"]["bags"] = {"total": total_bags, "existing": existing_count, "uploaded": uploaded_count}
        yield {"step": "bags", "status": "done", "message": f"数据集检查完成: {existing_count} 已存在, {uploaded_count} 已上传", "progress": 0.85}

        # ---- 步骤 4: 生成并上传配置 ----
        yield {"step": "config", "status": "start", "message": "生成推理配置文件...", "progress": 0.87}
        config_json = build_inference_config(
            task_id=task_id,
            llm_engine_path=llm_result["path"],
            vit_engine_path=vit_result["path"],
            remote_data_paths=remote_paths,
            prompt_text=prompt_text,
            prompt_type=prompt_type,
            pipeline_config=pipeline_config,
            prompt_key=prompt_key,
            max_tokens=max_tokens,
            img_input=img_input,
            extra_fields={
                "_task_id": task_id,
                "_prompt_type": prompt_type,
                "_bag_level": bag_level,
                "_sample_interval": sample_interval,
                "_sample_mode": sample_mode,
                "_timed_inference": timed_inference,
            },
        )

        os.makedirs("./configs", exist_ok=True)
        local_config_path = f"./configs/{task_id}.json"
        with open(local_config_path, "w", encoding="utf-8") as f:
            json.dump(config_json, f, ensure_ascii=False, indent=4)

        remote_config_path = f"{remote_work_dir}/{task_id}.json"
        ssh.upload_file(local_config_path, remote_config_path)
        result["config_uploaded"] = True
        result["config_path"] = local_config_path
        yield {"step": "config", "status": "done", "message": "配置文件已上传到域控", "progress": 0.92}

        # ---- 步骤 5: 触发推理 ----
        if trigger_task:
            yield {"step": "trigger", "status": "start", "message": "触发推理任务...", "progress": 0.95}
            ssh.execute(f'mkdir -p "{remote_work_dir}/logs"', realtime_output=False)
            cmd = (
                f'cd "{remote_work_dir}" && '
                f'export LD_LIBRARY_PATH=/app/im/common/lib:/app/m/common/lib:$LD_LIBRARY_PATH && '
                f'nohup python3 vlm_eval.py {task_id}.json '
                f'> logs/{task_id}.log 2>&1 &'
            )
            ssh.execute(cmd, realtime_output=False)
            result["triggered"] = True
            result["trigger_message"] = "任务已提交，后台执行中"
            yield {"step": "trigger", "status": "done", "message": "推理任务已触发", "progress": 0.98}

        # ---- 保存任务状态文件 ----
        initial_state = "inferencing" if result.get("triggered") else "created"
        _save_task_state(task_id, result, initial_state)
        
        yield {"step": "done", "status": "done", "message": f"任务 {task_id} 创建完成", "progress": 1.0, "result": result}

    except Exception as e:
        logger.error("任务创建过程出错: %s", e)
        result["error"] = str(e)
        # 保存失败状态
        _save_task_state(task_id, result, "failed")
        yield {"step": "error", "status": "error", "message": str(e), "progress": 0, "result": result}
    finally:
        ssh.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="创建 VLM 评测任务")
    parser.add_argument("--llm-engine", required=True, help="LLM 引擎目录名")
    parser.add_argument("--vit-engine", required=True, help="VIT 引擎目录名")
    parser.add_argument("--data-paths", nargs="+", required=True, help="Bag 路径列表")
    parser.add_argument("--prompt-type", default="xl", choices=["xl", "lrb"])
    parser.add_argument("--no-deploy", action="store_true", help="仅生成配置，不部署")

    args = parser.parse_args()

    result = create_eval_task(
        llm_engine=args.llm_engine,
        vit_engine=args.vit_engine,
        data_paths=args.data_paths,
        prompt_type=args.prompt_type,
        send_to_host=not args.no_deploy,
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))
