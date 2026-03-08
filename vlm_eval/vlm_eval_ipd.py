# SPDX-FileCopyrightText: Copyright (c) 2025 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import argparse
import json
import os
import struct
import subprocess
import sys

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png"}


def invoke_vlm_infer_test(args):
    cmd = [
        args.vlm_infer_test_path, "--libInferPath", args.libvlm_infer_path,
        "--modelType", args.model_type, "--llmEnginePath", args.llm_engine_dir,
        "--visualEnginePath", args.vit_engine_dir, "--inputFile",
        args.input_json, "--outputFile", args.output_json, "--staticImageSize",
        "--staticPrompt"
    ]
    if args.enable_eagle:
        cmd.append("--eagle3")

    print("设置环境变量")
    my_env = os.environ.copy()
    EDGELLM_PLUGIN_PATH = os.path.join(args.plugin_path,
                                       "libNvInfer_edgellm_plugin.so")
    LIB_PATH = args.plugin_path
    my_env["EDGELLM_PLUGIN_PATH"] = EDGELLM_PLUGIN_PATH
    if "LD_LIBRARY_PATH" in my_env:
        my_env["LD_LIBRARY_PATH"] = f"{LIB_PATH}:{my_env['LD_LIBRARY_PATH']}"
    else:
        my_env["LD_LIBRARY_PATH"] = LIB_PATH
    print(
        f"ENV['EDGELLM_PLUGIN_PATH']: {my_env['EDGELLM_PLUGIN_PATH']}\nENV['LD_LIBRARY_PATH']: {my_env['LD_LIBRARY_PATH']}"
    )

    print("执行命令：")
    print(" ".join(cmd))

    try:
        process = subprocess.Popen(cmd,
                                   stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT,
                                   text=True,
                                   encoding="utf-8",
                                   errors="replace",
                                   bufsize=1,
                                   env=my_env)

        # 实时打印输出
        for line in process.stdout:
            print(line, end="")

        process.wait()

        if process.returncode != 0:
            raise RuntimeError(
                f"vlm_infer_test 执行失败，返回码: {process.returncode}")

        print("vlm_infer_test 执行完成")

    except FileNotFoundError:
        raise FileNotFoundError(
            f"vlm_infer_test 不存在或不可执行: {args.vlm_infer_test_path}")


def get_png_size(path):
    with open(path, 'rb') as f:
        f.seek(16)
        width, height = struct.unpack('>II', f.read(8))
        return width, height


def get_jpg_size(path):
    with open(path, 'rb') as f:
        f.read(2)  # 跳过 SOI (FFD8)
        while True:
            byte = f.read(1)
            if not byte:
                break
            if byte != b'\xFF':
                continue

            marker = f.read(1)
            # SOF0 ~ SOF15（排除 DHT / DAC）
            if marker in [
                    b'\xC0', b'\xC1', b'\xC2', b'\xC3', b'\xC5', b'\xC6',
                    b'\xC7', b'\xC9', b'\xCA', b'\xCB', b'\xCD', b'\xCE',
                    b'\xCF'
            ]:
                f.read(3)  # 精度 + 高度前一字节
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
    params = {"type": "image", "camera": camera, "image": path}
    img_size = get_image_size(path)
    resize_size = RESIZE_PARAMS[model_type][
        "do_crop" if do_crop else "not_crop"]
    if img_size != resize_size:
        params["resize"] = resize_size
    if do_crop:
        params["crop_box"] = CROP_PARAMS[model_type][camera]
    return params


def generate_input_json(args):
    BATCH_SIZE = 1
    TEMPERATURE = 0.0
    TOP_P = 1.0
    TOP_K = 1
    MAX_GENERATE_LENGTH = args.max_tokens

    SYSTEM_PROMPT = "You are a helpful assistant."

    requests = []

    WIDE_SUB_DIR = "Images_resize/camera_forward_wide"
    FAR_SUB_DIR = "Images_resize/camera_forward_far"
    img_input = args.img_input
    for dir in args.data_paths:
        wide_images = []
        far_images = []
        if img_input == "front_wide" or img_input == "stitching":
            wide_images = [
                f for f in os.listdir(os.path.join(dir, WIDE_SUB_DIR))
                if os.path.splitext(f.lower())[1] in SUPPORTED_EXTS
            ]
        if img_input == "front_far" or img_input == "stitching":
            far_images = [
                f for f in os.listdir(os.path.join(dir, FAR_SUB_DIR))
                if os.path.splitext(f.lower())[1] in SUPPORTED_EXTS
            ]

        if img_input == "stitching":
            images = list(set(wide_images) & set(far_images))  # 交集
            for img in images:
                wide_image = os.path.join(dir, WIDE_SUB_DIR + "/" + img)
                far_image = os.path.join(dir, FAR_SUB_DIR + "/" + img)
                request = {
                    "messages": [{
                        "role": "system",
                        "content": SYSTEM_PROMPT
                    }, {
                        "role":
                        "user",
                        "content": [{
                            "type": "text",
                            "text": args.prompt
                        },
                                    generate_image_params(wide_image,
                                                          "wide",
                                                          args.model_type,
                                                          do_crop=True),
                                    generate_image_params(far_image,
                                                          "far",
                                                          args.model_type,
                                                          do_crop=True)]
                    }]
                }

                requests.append(request)
        else:
            images, camera, sub_dir = (
                wide_images, "wide",
                WIDE_SUB_DIR) if img_input == "front_wide" else (far_images,
                                                                 "far",
                                                                 FAR_SUB_DIR)
            for img in images:
                img_path = os.path.join(dir, sub_dir + "/" + img)
                request = {
                    "messages": [{
                        "role": "system",
                        "content": SYSTEM_PROMPT
                    }, {
                        "role":
                        "user",
                        "content": [{
                            "type": "text",
                            "text": args.prompt
                        },
                                    generate_image_params(img_path,
                                                          camera,
                                                          args.model_type,
                                                          do_crop=False)]
                    }]
                }

                requests.append(request)

    final_json = {
        "request_id": args.request_id,
        "batch_size": BATCH_SIZE,
        "temperature": TEMPERATURE,
        "top_p": TOP_P,
        "top_k": TOP_K,
        "max_generate_length": MAX_GENERATE_LENGTH,
        "requests": requests
    }

    with open(args.input_json, "w", encoding="utf-8") as f:
        json.dump(final_json, f, ensure_ascii=False, indent=4)


def load_config_to_args(json_path):
    # 读取JSON文件
    with open(json_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    # 初始化参数字典
    args = {}

    # 提取所有不以"_comment"结尾的字段
    for key, value in config.items():
        if not key.endswith('_comment'):
            args[key] = value

    def check_required_keys(required_keys, config_map):
        missing_keys = [key for key in required_keys if key not in config_map]
        return (len(missing_keys) == 0, missing_keys)

    required_keys = [
        "request_id",
        "prompt",
        "img_input",
        "max_tokens",
        "input_json",
        "output_json",
        "llm_engine_dir",
        "vit_engine_dir",
        "model_type",
        "libvlm_infer_path",
        "vlm_infer_test_path",
        "plugin_path",
        "enable_eagle",
        "data_paths",
    ]
    all_present, missing = check_required_keys(required_keys, args)

    if not all_present:
        print(f"Json 中缺失以下key: {missing}")
        exit(-1)

    print("JSON配置参数:")
    for key, value in args.items():
        print(f"{key}: {value}")
    args = argparse.Namespace(**args)
    return args


def main():
    if len(sys.argv) != 2:
        print("Usage: python vlm_eval.py params.json")
        exit(-1)

    args = load_config_to_args(sys.argv[1])

    if args.prompt == "default":
        args.prompt = "图片为相同时刻下，Far与Wide相机拍摄到的场景拼接照片。沿y轴方向[0,274]为far相机图像，[274,504]为Wide相机图像。根据图像，描述当前场景光照情况与道路状况，特别关注是 否存在施工区域与占道情况，并给出合理化驾驶建议"
        print(f"use default prompt: {args.prompt}")
    generate_input_json(args)

    invoke_vlm_infer_test(args)


if __name__ == "__main__":
    main()
