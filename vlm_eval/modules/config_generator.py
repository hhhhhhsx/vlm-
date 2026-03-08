import time


def generate_inference_config(model_name, test_set_name, prompt, pipeline_config,
                              output_json_name="inference_result.json"):
    """根据用户参数和流水线配置生成推理用的 JSON 配置。

    Args:
        model_name: 模型名称，如 "qwen3_vl_fp8"
        test_set_name: 数据集名称，如 "sample_10bags"
        prompt: 提示词，"default" 则保留让 vlm_eval.py 使用内置默认值
        pipeline_config: 从 pipeline_config.yaml 加载的完整字典
        output_json_name: 远程输出 JSON 文件名

    Returns:
        dict: 与 sample_fp8_0123.json 格式一致的配置字典
    """
    models = pipeline_config.get("models", {})
    if model_name not in models:
        available = ", ".join(models.keys())
        raise ValueError(f"未知的模型 '{model_name}'，可用模型: {available}")

    datasets = pipeline_config.get("datasets", {})
    if test_set_name not in datasets:
        available = ", ".join(datasets.keys())
        raise ValueError(f"未知的数据集 '{test_set_name}'，可用数据集: {available}")

    model_cfg = models[model_name]
    dataset_cfg = datasets[test_set_name]
    remote_cfg = pipeline_config.get("remote", {})
    inference_cfg = pipeline_config.get("inference", {})

    data_root = remote_cfg.get("data_root", "/opt/update/vlm_bag")
    remote_work_dir = remote_cfg.get("work_dir", "/home/nvidia/vlm_eval")

    data_paths = []
    for bag in dataset_cfg.get("data_paths", []):
        bag = bag.strip().rstrip("/")
        data_paths.append(f"{data_root}/{bag}/")

    config = {
        "request_id": f"eval_{int(time.time())}",
        "prompt": prompt,
        "img_input": inference_cfg.get("img_input", "stitching"),
        "max_tokens": inference_cfg.get("max_tokens", 32),
        "input_json": f"{remote_work_dir}/input_to_cpp.json",
        "output_json": f"{remote_work_dir}/{output_json_name}",
        "llm_engine_dir": model_cfg["llm_engine_dir"],
        "vit_engine_dir": model_cfg["vit_engine_dir"],
        "model_type": model_cfg["model_type"],
        "libvlm_infer_path": inference_cfg.get("libvlm_infer_path",
                                                "./build/examples/llm/libvlm_infer.so"),
        "vlm_infer_test_path": inference_cfg.get("vlm_infer_test_path",
                                                  "./build/examples/llm/vlm_infer_test"),
        "plugin_path": inference_cfg.get("plugin_path", "./build"),
        "enable_eagle": inference_cfg.get("enable_eagle", False),
        "data_paths": data_paths,
    }

    return config
