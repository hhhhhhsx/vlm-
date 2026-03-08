#!/usr/bin/env python3
"""VLM 自动化评测流水线主入口。

用法:
  # 完整流程: 生成配置 -> SSH推理 -> 下载结果 -> 后处理
  python run_vlm_eval.py --model qwen3_vl_fp8 --test-set sample_10bags --prompt "default"

  # 仅后处理（跳过远程推理）
  python run_vlm_eval.py --postprocess-only results/xxx/inference_result.json
"""
import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime

import yaml

# 确保项目根目录在 sys.path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from modules.config_generator import generate_inference_config
from modules.ssh_executor import SSHExecutor
from modules.postprocessor import run_postprocess_pipeline, run_bag_level_pipeline


def setup_logging(log_file=None):
    """配置日志: 同时输出到控制台和文件。"""
    logger = logging.getLogger("vlm_eval_pipeline")
    logger.setLevel(logging.DEBUG)

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(formatter)
    logger.addHandler(ch)

    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(formatter)
        logger.addHandler(fh)

    return logger


def load_pipeline_config(config_path):
    """加载 YAML 配置文件。"""
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def upload_bags(args, config, logger):
    """上传本地 bag 目录到域控制器。"""
    ssh_cfg = config.get("ssh", {})
    remote_data_root = config.get("remote", {}).get("data_root", "/opt/update/vlm_bag")

    ssh = SSHExecutor(
        host=ssh_cfg["host"],
        port=ssh_cfg.get("port", 22),
        username=ssh_cfg["username"],
        password=ssh_cfg["password"],
        timeout=ssh_cfg.get("timeout", 30),
    )

    try:
        logger.info("=" * 50)
        logger.info("阶段 0: 上传 bag 数据到域控制器")
        logger.info("=" * 50)
        ssh.connect()

        for local_dir in args.upload_bags:
            local_dir = os.path.abspath(local_dir)
            if not os.path.isdir(local_dir):
                logger.error("本地目录不存在，跳过: %s", local_dir)
                continue
            bag_name = os.path.basename(local_dir)
            remote_dir = remote_data_root + "/" + bag_name
            logger.info("上传 bag: %s -> %s", local_dir, remote_dir)
            file_count, total_bytes = ssh.upload_directory(local_dir, remote_dir)
            logger.info("bag '%s' 上传完成: %d 个文件, %.1f MB",
                        bag_name, file_count, total_bytes / 1048576)
    finally:
        ssh.close()

    logger.info("所有 bag 目录上传完成!")


def run_full_pipeline(args, config, logger):
    """执行完整流水线: 配置生成 -> SSH推理 -> 下载 -> 后处理。"""
    # 验证参数
    models = config.get("models", {})
    if args.model not in models:
        available = ", ".join(models.keys())
        logger.error("未知模型 '%s'，可用模型: %s", args.model, available)
        sys.exit(1)

    datasets = config.get("datasets", {})
    if args.test_set not in datasets:
        available = ", ".join(datasets.keys())
        logger.error("未知数据集 '%s'，可用数据集: %s", args.test_set, available)
        sys.exit(1)

    # 创建结果目录 (命名规范: timestamp_model_prompttype)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    task_id = f"{timestamp}_{args.model}_{args.prompt_type}"
    results_dir = config.get("local", {}).get("results_dir", "./results")
    run_dir = os.path.join(results_dir, task_id)
    os.makedirs(run_dir, exist_ok=True)
    logger.info("任务 ID: %s", task_id)
    logger.info("结果目录: %s", run_dir)

    # 生成推理配置
    prompt = args.prompt if args.prompt else "default"
    result_json_name = f"result_{task_id}.json"
    inference_config = generate_inference_config(
        model_name=args.model,
        test_set_name=args.test_set,
        prompt=prompt,
        pipeline_config=config,
        output_json_name=result_json_name,
    )

    config_filename = f"{task_id}.json"
    config_path = os.path.join(run_dir, config_filename)
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(inference_config, f, ensure_ascii=False, indent=4)
    logger.info("推理配置已生成: %s", config_path)

    # SSH 连接与远程执行
    ssh_cfg = config.get("ssh", {})
    remote_cfg = config.get("remote", {})
    remote_work_dir = remote_cfg.get("work_dir", "/home/nvidia/vlm_eval")
    remote_config_path = f"{remote_work_dir}/{config_filename}"
    remote_output_path = inference_config["output_json"]

    ssh = SSHExecutor(
        host=ssh_cfg["host"],
        port=ssh_cfg.get("port", 22),
        username=ssh_cfg["username"],
        password=ssh_cfg["password"],
        timeout=ssh_cfg.get("timeout", 30),
    )

    local_result_json = os.path.join(run_dir, result_json_name)

    try:
        logger.info("=" * 50)
        logger.info("阶段 1: SSH 连接域控制器")
        logger.info("=" * 50)
        ssh.connect()

        logger.info("上传推理配置到域控制器...")
        ssh.upload_file(config_path, remote_config_path)

        logger.info("=" * 50)
        logger.info("阶段 2: 远程执行推理")
        logger.info("=" * 50)
        eval_script = "vlm_eval_timed.py" if args.timed else "vlm_eval.py"
        if args.timed:
            logger.info("使用精确耗时模式 (vlm_eval_timed.py)")
        cmd = f"cd {remote_work_dir} && python3 {eval_script} {config_filename}"
        exit_code, stdout, stderr = ssh.execute(cmd, realtime_output=True)

        if exit_code != 0:
            logger.error("远程推理失败，返回码: %d", exit_code)
            if stderr.strip():
                logger.error("stderr:\n%s", stderr.strip()[:2000])
            sys.exit(1)

        logger.info("=" * 50)
        logger.info("阶段 3: 下载推理结果")
        logger.info("=" * 50)
        ssh.download_file(remote_output_path, local_result_json)

    finally:
        ssh.close()

    # 后处理
    logger.info("=" * 50)
    logger.info("阶段 4: 本地后处理")
    logger.info("=" * 50)
    human_labels_path = config.get("local", {}).get("human_labels_xlsx", "")
    if not human_labels_path or not os.path.exists(human_labels_path):
        logger.error("人工标注总表不存在: %s", human_labels_path)
        sys.exit(1)

    # 根据 prompt_type 选择匹配模式
    match_mode = "dict" if args.prompt_type == "lrb" else "classes"
    logger.info("提示词类型: %s -> 匹配模式: %s", args.prompt_type, match_mode)

    metrics = run_postprocess_pipeline(
        result_json_path=local_result_json,
        output_dir=run_dir,
        human_labels_xlsx=human_labels_path,
        match_mode=match_mode,
    )

    _print_metrics(metrics, logger)
    logger.info("全部完成! 结果目录: %s", run_dir)
    return metrics


def run_full_pipeline_bag_level(args, config, logger):
    """执行完整流水线 (Bag 级别模式)。"""
    # 验证参数
    models = config.get("models", {})
    if args.model not in models:
        available = ", ".join(models.keys())
        logger.error("未知模型 '%s'，可用模型: %s", args.model, available)
        sys.exit(1)

    datasets = config.get("datasets", {})
    if args.test_set not in datasets:
        available = ", ".join(datasets.keys())
        logger.error("未知数据集 '%s'，可用数据集: %s", args.test_set, available)
        sys.exit(1)

    # 创建结果目录 (命名规范: timestamp_model_prompttype_bag)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    task_id = f"{timestamp}_{args.model}_{args.prompt_type}_bag"
    results_dir = config.get("local", {}).get("results_dir", "./results")
    run_dir = os.path.join(results_dir, task_id)
    os.makedirs(run_dir, exist_ok=True)
    logger.info("任务 ID: %s", task_id)
    logger.info("结果目录: %s", run_dir)
    logger.info("Bag 级别模式: interval=%s, mode=%s", args.sample_interval, args.sample_mode)

    # 生成推理配置
    prompt = args.prompt if args.prompt else "default"
    result_json_name = f"result_{task_id}.json"
    inference_config = generate_inference_config(
        model_name=args.model,
        test_set_name=args.test_set,
        prompt=prompt,
        pipeline_config=config,
        output_json_name=result_json_name,
    )

    config_filename = f"{task_id}.json"
    config_path = os.path.join(run_dir, config_filename)
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(inference_config, f, ensure_ascii=False, indent=4)
    logger.info("推理配置已生成: %s", config_path)

    # SSH 连接与远程执行
    ssh_cfg = config.get("ssh", {})
    remote_cfg = config.get("remote", {})
    remote_work_dir = remote_cfg.get("work_dir", "/home/nvidia/vlm_eval")
    remote_config_path = f"{remote_work_dir}/{config_filename}"
    remote_output_path = inference_config["output_json"]

    ssh = SSHExecutor(
        host=ssh_cfg["host"],
        port=ssh_cfg.get("port", 22),
        username=ssh_cfg["username"],
        password=ssh_cfg["password"],
        timeout=ssh_cfg.get("timeout", 30),
    )

    local_result_json = os.path.join(run_dir, result_json_name)

    try:
        logger.info("=" * 50)
        logger.info("阶段 1: SSH 连接域控制器")
        logger.info("=" * 50)
        ssh.connect()

        logger.info("上传推理配置到域控制器...")
        ssh.upload_file(config_path, remote_config_path)

        logger.info("=" * 50)
        logger.info("阶段 2: 远程执行推理")
        logger.info("=" * 50)
        eval_script = "vlm_eval_timed.py" if args.timed else "vlm_eval.py"
        if args.timed:
            logger.info("使用精确耗时模式 (vlm_eval_timed.py)")
        cmd = f"cd {remote_work_dir} && python3 {eval_script} {config_filename}"
        exit_code, stdout, stderr = ssh.execute(cmd, realtime_output=True)

        if exit_code != 0:
            logger.error("远程推理失败，返回码: %d", exit_code)
            if stderr.strip():
                logger.error("stderr:\n%s", stderr.strip()[:2000])
            sys.exit(1)

        logger.info("=" * 50)
        logger.info("阶段 3: 下载推理结果")
        logger.info("=" * 50)
        ssh.download_file(remote_output_path, local_result_json)

    finally:
        ssh.close()

    # 后处理 (Bag 级别)
    logger.info("=" * 50)
    logger.info("阶段 4: 本地后处理 (Bag 级别)")
    logger.info("=" * 50)
    human_labels_path = config.get("local", {}).get("human_labels_xlsx", "")
    if not human_labels_path or not os.path.exists(human_labels_path):
        logger.error("人工标注总表不存在: %s", human_labels_path)
        sys.exit(1)

    # 根据 prompt_type 选择匹配模式
    match_mode = "dict" if args.prompt_type == "lrb" else "classes"
    logger.info("提示词类型: %s -> 匹配模式: %s", args.prompt_type, match_mode)

    metrics = run_bag_level_pipeline(
        result_json_path=local_result_json,
        output_dir=run_dir,
        human_labels_xlsx=human_labels_path,
        sample_interval=args.sample_interval,
        sample_mode=args.sample_mode,
        match_mode=match_mode,
    )

    _print_metrics(metrics, logger)
    logger.info("全部完成! 结果目录: %s", run_dir)
    return metrics


def run_postprocess_only(args, config, logger):
    """仅执行后处理流水线。"""
    json_path = args.postprocess_only
    if not os.path.exists(json_path):
        logger.error("JSON 文件不存在: %s", json_path)
        sys.exit(1)

    # 使用 JSON 所在目录作为输出目录
    output_dir = os.path.dirname(os.path.abspath(json_path))
    human_labels_path = config.get("local", {}).get("human_labels_xlsx", "")
    if not human_labels_path or not os.path.exists(human_labels_path):
        logger.error("人工标注总表不存在: %s", human_labels_path)
        sys.exit(1)

    # 根据 prompt_type 选择匹配模式
    match_mode = "dict" if args.prompt_type == "lrb" else "classes"
    logger.info("提示词类型: %s -> 匹配模式: %s", args.prompt_type, match_mode)

    if args.bag_level:
        logger.info("后处理模式 (Bag 级别): %s", json_path)
        logger.info("  抽帧间隔: %s, 模式: %s", args.sample_interval, args.sample_mode)
        metrics = run_bag_level_pipeline(
            result_json_path=json_path,
            output_dir=output_dir,
            human_labels_xlsx=human_labels_path,
            sample_interval=args.sample_interval,
            sample_mode=args.sample_mode,
            match_mode=match_mode,
        )
    else:
        logger.info("后处理模式: %s", json_path)
        metrics = run_postprocess_pipeline(
            result_json_path=json_path,
            output_dir=output_dir,
            human_labels_xlsx=human_labels_path,
            match_mode=match_mode,
        )

    _print_metrics(metrics, logger)
    logger.info("后处理完成! 结果目录: %s", output_dir)
    return metrics


def _print_metrics(metrics, logger):
    """打印评测指标摘要。"""
    logger.info("=" * 50)
    if metrics.get("bag_level"):
        logger.info("评测指标 (Bag 级别抽帧: %s=%s)",
                    metrics.get("sample_mode", "time"),
                    metrics.get("sample_interval", 1.0))
    else:
        logger.info("评测指标")
    logger.info("=" * 50)
    logger.info("TP=%d  FP=%d  TN=%d  FN=%d  Skip=%d",
                metrics["tp"], metrics["fp"], metrics["tn"], metrics["fn"],
                metrics["skip"])
    for key in ["准确率(Accuracy)", "精确率(Precision)", "召回率(Recall)",
                "误检率(FPR/误报率)", "漏检率(FNR/漏报率)"]:
        logger.info("  %s: %s%%", key, metrics[key])
    if "latency" in metrics:
        s = metrics["latency"]
        logger.info("-" * 50)
        logger.info("推理耗时: 平均 %.2f ms | 中位数 %.2f ms | P95 %.2f ms | P99 %.2f ms",
                    s.get("mean_ms", 0), s.get("median_ms", 0),
                    s.get("p95_ms", 0), s.get("p99_ms", 0))


def main():
    parser = argparse.ArgumentParser(
        description="VLM 自动化评测流水线",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 完整流程
  python run_vlm_eval.py --model qwen3_vl_fp8 --test-set sample_10bags --prompt "default"

  # 仅后处理
  python run_vlm_eval.py --postprocess-only results/xxx/inference_result.json

  # Bag 级别评测（每秒抽 1 帧）
  python run_vlm_eval.py --postprocess-only results/xxx/inference_result.json --bag-level

  # Bag 级别评测（每 10 帧抽 1 帧）
  python run_vlm_eval.py --postprocess-only results/xxx/inference_result.json --bag-level --sample-interval 10 --sample-mode frame

  # 上传 bag 目录到域控制器 + 完整推理流程
  python run_vlm_eval.py --upload-bags ./bags/bag_001 ./bags/bag_002 --model qwen3_vl_fp8 --test-set sample_10bags

  # 仅上传 bag 目录（不执行推理和后处理）
  python run_vlm_eval.py --upload-bags ./bags/bag_001 ./bags/bag_002

  # 指定配置文件
  python run_vlm_eval.py --config my_config.yaml --model qwen3_vl_fp16 --test-set sample_10bags
""",
    )

    parser.add_argument("--config", default="config/pipeline_config.yaml",
                        help="流水线配置文件路径 (default: config/pipeline_config.yaml)")
    parser.add_argument("--model",
                        help="模型名称 (如 qwen3_vl_fp8, qwen3_vl_fp16)")
    parser.add_argument("--test-set",
                        help="数据集名称 (在配置文件 datasets 中定义)")
    parser.add_argument("--prompt", default="default",
                        help="提示词，'default' 使用 vlm_eval.py 内置默认值")
    parser.add_argument("--postprocess-only", metavar="JSON_PATH",
                        help="仅执行后处理，跳过远程推理。传入推理结果 JSON 路径")
    parser.add_argument("--upload-bags", nargs="+", metavar="DIR",
                        help="上传本地 bag 目录到域控制器 (可指定多个目录)")
    parser.add_argument("--bag-level", action="store_true",
                        help="启用 Bag 级别评测模式（按时间/帧数抽帧）")
    parser.add_argument("--sample-interval", type=float, default=1.0,
                        help="抽帧间隔：时间模式为秒，帧数模式为帧数 (默认 1.0)")
    parser.add_argument("--sample-mode", choices=["time", "frame"], default="time",
                        help="抽帧模式: time 按时间间隔，frame 按帧数间隔 (默认 time)")
    parser.add_argument("--timed", action="store_true",
                        help="使用 vlm_eval_timed.py 精确记录每张图片推理耗时（较慢）")
    parser.add_argument("--prompt-type", choices=["xl", "lrb"], default="xl",
                        help="提示词类型: xl (YAML格式关键词匹配), lrb (JSON格式字典解析)")

    args = parser.parse_args()

    # 切换到项目根目录
    os.chdir(PROJECT_ROOT)

    # 加载配置
    if not os.path.exists(args.config):
        print(f"配置文件不存在: {args.config}", file=sys.stderr)
        sys.exit(1)
    config = load_pipeline_config(args.config)

    # 设置日志
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_dir = os.path.join(
        config.get("local", {}).get("results_dir", "./results"), "logs"
    )
    log_file = os.path.join(log_dir, f"run_{timestamp}.log")
    logger = setup_logging(log_file)

    if args.postprocess_only:
        run_postprocess_only(args, config, logger)
    elif args.upload_bags and not args.model and not args.test_set:
        # 仅上传 bag 目录，不执行推理
        upload_bags(args, config, logger)
    else:
        if not args.model or not args.test_set:
            parser.error("完整模式需要 --model 和 --test-set 参数")
        if args.upload_bags:
            # 先上传 bag，再执行完整流水线
            upload_bags(args, config, logger)
        if args.bag_level:
            run_full_pipeline_bag_level(args, config, logger)
        else:
            run_full_pipeline(args, config, logger)


if __name__ == "__main__":
    main()
