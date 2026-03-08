#!/usr/bin/env python3
"""VLM 推理脚本（带精确耗时统计）。

与 vlm_eval.py 功能相同，但逐张图片调用推理并记录真实耗时。

用法:
  python vlm_eval_timed.py params.json
"""
import argparse
import json
import os
import struct
import subprocess
import sys
import tempfile
import time

from PIL import Image

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png"}
RESIZE_PARAMS = {
    "qwen3_vl": {
        "do_crop": [960, 540],
        "not_crop": [960, 512]
    },
    "qwen2_vl": {
        "do_crop": [960, 540],
        "not_crop": [952, 504]
    }
}
CROP_PARAMS = {
    "qwen3_vl": {
        "wide": [0, 160, 960, 390],
        "far": [0, 146, 960, 428]
    },
    "qwen2_vl": {
        "wide": [0, 160, 952, 390],
        "far": [0, 154, 952, 428]
    }
}


def get_png_size(path):
    with open(path, 'rb') as f:
        f.seek(16)
        width, height = struct.unpack('>II', f.read(8))
        return width, height


def get_jpg_size(path):
    with open(path, 'rb') as f:
        f.read(2)
        while True:
            byte = f.read(1)
            if not byte:
                break
            if byte != b'\xFF':
                continue
            marker = f.read(1)
            if marker in [
                    b'\xC0', b'\xC1', b'\xC2', b'\xC3', b'\xC5', b'\xC6',
                    b'\xC7', b'\xC9', b'\xCA', b'\xCB', b'\xCD', b'\xCE',
                    b'\xCF'
            ]:
                f.read(3)
                height = int.from_bytes(f.read(2), 'big')
                width = int.from_bytes(f.read(2), 'big')
                return width, height
            else:
                size = int.from_bytes(f.read(2), 'big') - 2
                f.read(size)
    raise ValueError("Not a valid JPEG file")


def get_image_size(path):
    with open(path, 'rb') as f:
        header = f.read(8)
    if header.startswith(b'\x89PNG'):
        return get_png_size(path)
    elif header.startswith(b'\xFF\xD8'):
        return get_jpg_size(path)
    else:
        raise ValueError("Unsupported image format")


def generate_image_params(path, camera, model_type, do_crop):
    params = {"type": "image", "camera": camera, "image": path}
    img_size = get_image_size(path)
    resize_size = RESIZE_PARAMS[model_type]["do_crop" if do_crop else "not_crop"]
    if img_size != resize_size:
        params["resize"] = resize_size
    if do_crop:
        params["crop_box"] = CROP_PARAMS[model_type][camera]
    return params


def _resize_if_needed(img, size):
    target_w, target_h = size
    w, h = img.size
    if w == target_w and h == target_h:
        return img
    return img.resize((target_w, target_h), resample=Image.LANCZOS)


def _crop_image(img, crop_box):
    x0, y0, x1, y1 = crop_box
    return img.crop((x0, y0, x1, y1))


def build_stitch_image(wide_path, far_path, model_type):
    try:
        wide = Image.open(wide_path).convert("RGB")
        far = Image.open(far_path).convert("RGB")
    except Exception:
        return None
    resize_size = RESIZE_PARAMS[model_type]["do_crop"]
    wide = _resize_if_needed(wide, resize_size)
    far = _resize_if_needed(far, resize_size)
    wide = _crop_image(wide, CROP_PARAMS[model_type]["wide"])
    far = _crop_image(far, CROP_PARAMS[model_type]["far"])
    width = max(wide.size[0], far.size[0])
    height = far.size[1] + wide.size[1]
    stitched = Image.new("RGB", (width, height))
    stitched.paste(far, (0, 0))
    stitched.paste(wide, (0, far.size[1]))
    return stitched


def setup_env(args):
    """设置环境变量。"""
    my_env = os.environ.copy()
    EDGELLM_PLUGIN_PATH = os.path.join(args.plugin_path, "libNvInfer_edgellm_plugin.so")
    LIB_PATH = args.plugin_path
    my_env["EDGELLM_PLUGIN_PATH"] = EDGELLM_PLUGIN_PATH
    if "LD_LIBRARY_PATH" in my_env:
        my_env["LD_LIBRARY_PATH"] = f"{LIB_PATH}:{my_env['LD_LIBRARY_PATH']}"
    else:
        my_env["LD_LIBRARY_PATH"] = LIB_PATH
    return my_env


def invoke_vlm_infer_single(args, input_json_path, output_json_path, env):
    """调用 vlm_infer_test 推理单张图片。"""
    cmd = [
        args.vlm_infer_test_path, "--libInferPath", args.libvlm_infer_path,
        "--modelType", args.model_type, "--llmEnginePath", args.llm_engine_dir,
        "--visualEnginePath", args.vit_engine_dir, "--inputFile",
        input_json_path, "--outputFile", output_json_path, "--staticImageSize",
        "--staticPrompt"
    ]
    if args.enable_eagle:
        cmd.append("--eagle3")

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env
    )
    
    # 静默运行，不打印日志
    for _ in process.stdout:
        pass
    
    process.wait()
    return process.returncode == 0


def extract_image_path_from_request(request):
    """从 request 中提取图片路径。"""
    for msg in request.get("messages", []):
        if msg.get("role") == "user":
            content = msg.get("content", [])
            for item in content:
                if isinstance(item, dict) and item.get("type") == "image":
                    return item.get("image", "")
    return ""


def generate_requests(args):
    """生成所有请求（与 vlm_eval.py 相同逻辑）。"""
    SYSTEM_PROMPT = "You are a helpful assistant."
    WIDE_SUB_DIR = "Images_resize/camera_forward_wide"
    FAR_SUB_DIR = "Images_resize/camera_forward_far"
    STITCH_SUB_DIR = "Images_resize/model_input"

    requests = []
    img_input = args.img_input

    for dir_path in args.data_paths:
        wide_images = []
        far_images = []

        if img_input in ("front_wide", "stitching"):
            wide_dir = os.path.join(dir_path, WIDE_SUB_DIR)
            if os.path.isdir(wide_dir):
                wide_images = [
                    f for f in os.listdir(wide_dir)
                    if os.path.splitext(f.lower())[1] in SUPPORTED_EXTS
                ]

        if img_input in ("front_far", "stitching"):
            far_dir = os.path.join(dir_path, FAR_SUB_DIR)
            if os.path.isdir(far_dir):
                far_images = [
                    f for f in os.listdir(far_dir)
                    if os.path.splitext(f.lower())[1] in SUPPORTED_EXTS
                ]

        if img_input == "stitching":
            images = sorted(set(wide_images) & set(far_images))
            for img in images:
                wide_image = os.path.join(dir_path, WIDE_SUB_DIR, img)
                far_image = os.path.join(dir_path, FAR_SUB_DIR, img)
                stitch_dir = os.path.join(dir_path, STITCH_SUB_DIR)
                os.makedirs(stitch_dir, exist_ok=True)
                stitch_path = os.path.join(stitch_dir, os.path.splitext(img)[0] + ".png")

                if not os.path.exists(stitch_path):
                    stitched = build_stitch_image(wide_image, far_image, args.model_type)
                    if stitched is not None:
                        stitched.save(stitch_path, format="PNG")

                if not os.path.exists(stitch_path):
                    continue

                request = {
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": args.prompt},
                                generate_image_params(stitch_path, "wide", args.model_type, do_crop=False)
                            ]
                        }
                    ],
                    "_bag_name": os.path.basename(dir_path),
                    "_image_name": img,
                }
                requests.append(request)
        else:
            images, camera, sub_dir = (
                (wide_images, "wide", WIDE_SUB_DIR)
                if img_input == "front_wide"
                else (far_images, "far", FAR_SUB_DIR)
            )
            for img in sorted(images):
                img_path = os.path.join(dir_path, sub_dir, img)
                request = {
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": args.prompt},
                                generate_image_params(img_path, camera, args.model_type, do_crop=False)
                            ]
                        }
                    ],
                    "_bag_name": os.path.basename(dir_path),
                    "_image_name": img,
                }
                requests.append(request)

    return requests


def run_inference_with_timing(args, requests, env):
    """逐张图片推理并记录耗时。"""
    BATCH_SIZE = 1
    TEMPERATURE = 0.0
    TOP_P = 1.0
    TOP_K = 1
    MAX_GENERATE_LENGTH = args.max_tokens

    results = []
    total = len(requests)

    print(f"\n开始推理，共 {total} 张图片...")
    print("=" * 60)

    for idx, request in enumerate(requests, 1):
        bag_name = request.pop("_bag_name", "")
        image_name = request.pop("_image_name", "")
        image_path = extract_image_path_from_request(request)

        # 创建单图输入 JSON
        single_input = {
            "request_id": f"{args.request_id}_{idx}",
            "batch_size": BATCH_SIZE,
            "temperature": TEMPERATURE,
            "top_p": TOP_P,
            "top_k": TOP_K,
            "max_generate_length": MAX_GENERATE_LENGTH,
            "requests": [request]
        }

        # 使用临时文件
        with tempfile.NamedTemporaryFile(mode='w', suffix='_in.json', delete=False) as f_in:
            json.dump(single_input, f_in, ensure_ascii=False)
            tmp_input = f_in.name

        tmp_output = tmp_input.replace('_in.json', '_out.json')

        # 记录推理耗时
        start_time = time.perf_counter()
        success = invoke_vlm_infer_single(args, tmp_input, tmp_output, env)
        end_time = time.perf_counter()

        latency_ms = (end_time - start_time) * 1000

        # 读取推理结果
        inferenced_result = ""
        if success and os.path.exists(tmp_output):
            try:
                with open(tmp_output, 'r', encoding='utf-8') as f:
                    output_data = json.load(f)
                    if output_data.get("responses"):
                        inferenced_result = output_data["responses"][0].get("response", "")
            except Exception:
                pass

        # 清理临时文件
        try:
            os.unlink(tmp_input)
            if os.path.exists(tmp_output):
                os.unlink(tmp_output)
        except Exception:
            pass

        result_entry = {
            "wide": image_path,  # 兼容原有 json_to_excel 格式
            "bag_name": bag_name,
            "image_name": image_name,
            "image_path": image_path,
            "inferenced_result": inferenced_result,
            "infecenced_latency": round(latency_ms, 2),
            "success": success,
        }
        results.append(result_entry)

        # 进度显示
        if idx % 10 == 0 or idx == total:
            print(f"[{idx}/{total}] {bag_name}/{image_name} - {latency_ms:.1f} ms")

    print("=" * 60)
    print(f"推理完成，共 {total} 张图片")

    return results


def load_config_to_args(json_path):
    """加载配置文件。"""
    with open(json_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    args = {}
    for key, value in config.items():
        if not key.endswith('_comment'):
            args[key] = value

    required_keys = [
        "request_id", "prompt", "img_input", "max_tokens",
        "output_json", "llm_engine_dir", "vit_engine_dir",
        "model_type", "libvlm_infer_path", "vlm_infer_test_path",
        "plugin_path", "enable_eagle", "data_paths",
    ]

    missing = [k for k in required_keys if k not in args]
    if missing:
        print(f"配置文件缺失以下字段: {missing}")
        sys.exit(1)

    print("配置参数:")
    for key, value in args.items():
        print(f"  {key}: {value}")

    return argparse.Namespace(**args)


def main():
    if len(sys.argv) != 2:
        print("Usage: python vlm_eval_timed.py params.json")
        sys.exit(1)

    args = load_config_to_args(sys.argv[1])

    if args.prompt == "default":
        args.prompt = (
            "图片为相同时刻下，Far与Wide相机拍摄到的场景拼接照片。"
            "沿y轴方向[0,274]为far相机图像，[274,504]为Wide相机图像。"
            "根据图像，描述当前场景光照情况与道路状况，特别关注是否存在施工区域与占道情况，"
            "并给出合理化驾驶建议"
        )
        print(f"使用默认 prompt")

    # 设置环境
    env = setup_env(args)
    print(f"\nENV['EDGELLM_PLUGIN_PATH']: {env['EDGELLM_PLUGIN_PATH']}")
    print(f"ENV['LD_LIBRARY_PATH']: {env['LD_LIBRARY_PATH']}")

    # 生成请求列表
    requests = generate_requests(args)
    print(f"\n共生成 {len(requests)} 个推理请求")

    if not requests:
        print("没有找到需要推理的图片")
        sys.exit(1)

    # 执行推理并记录耗时
    results = run_inference_with_timing(args, requests, env)

    # 计算统计信息
    latencies = [r["infecenced_latency"] for r in results if r["success"]]
    if latencies:
        avg_latency = sum(latencies) / len(latencies)
        min_latency = min(latencies)
        max_latency = max(latencies)
        total_latency = sum(latencies)
    else:
        avg_latency = min_latency = max_latency = total_latency = 0

    # 生成输出 JSON
    output_data = {
        "request_id": args.request_id,
        "total_images": len(results),
        "successful_images": len(latencies),
        "total_latency_ms": round(total_latency, 2),
        "avg_latency_ms": round(avg_latency, 2),
        "min_latency_ms": round(min_latency, 2),
        "max_latency_ms": round(max_latency, 2),
        "responses": results,
    }

    with open(args.output_json, 'w', encoding='utf-8') as f:
        json.dump(output_data, f, ensure_ascii=False, indent=4)

    print(f"\n结果已保存: {args.output_json}")
    print(f"耗时统计: 平均 {avg_latency:.1f} ms, 最小 {min_latency:.1f} ms, 最大 {max_latency:.1f} ms")
    print(f"总耗时: {total_latency/1000:.1f} 秒")


if __name__ == "__main__":
    main()
