#!/usr/bin/env python3
"""VLM 评测系统 API 服务器。

启动方式:
    python api_server.py --host 0.0.0.0 --port 5000

依赖:
    pip install flask flask-cors pyyaml paramiko openpyxl
"""
import os
import sys
import logging

# 配置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# 确保项目根目录在 sys.path
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


def create_app(pipeline_config_path: str = "config/pipeline_config.yaml"):
    """创建完整的 Flask 应用。"""
    try:
        from flask import Flask, request, jsonify, send_file
        from flask_cors import CORS
        import yaml
    except ImportError as e:
        print(f"依赖未安装: {e}")
        print("请运行: pip install flask flask-cors pyyaml")
        return None
    
    app = Flask(__name__)
    
    # 启用 CORS
    CORS(app, resources={r"/api/*": {"origins": "*"}})
    
    # 加载配置
    config_path = os.path.join(_PROJECT_ROOT, pipeline_config_path)
    with open(config_path, "r", encoding="utf-8") as f:
        pipeline_config = yaml.safe_load(f)
    
    # ---------- 配置查询接口 ----------
    
    @app.route("/api/v1/config/models", methods=["GET"])
    def get_models():
        """获取可用模型列表（兼容旧接口）。"""
        models = pipeline_config.get("models", {})
        model_list = []
        for name, cfg in models.items():
            model_list.append({
                "name": name,
                "model_type": cfg.get("model_type", ""),
                "description": cfg.get("description", name),
            })
        return jsonify({"models": model_list})
    
    @app.route("/api/v1/config/modules", methods=["GET"])
    def get_modules():
        """扫描modules目录，返回可用的LLM和VIT引擎列表。"""
        modules_cfg = pipeline_config.get("modules", {})
        base_path = modules_cfg.get("base_path", "")
        
        llm_list = []
        vit_list = []
        
        if os.path.isdir(base_path):
            for name in sorted(os.listdir(base_path)):
                full_path = os.path.join(base_path, name)
                if not os.path.isdir(full_path):
                    continue
                if name.startswith("llm_") and name.endswith("_engine"):
                    # 提取精度标签: llm_fp8_engine -> fp8
                    precision = name.replace("llm_", "").replace("_engine", "")
                    llm_list.append({
                        "name": name,
                        "precision": precision,
                        "path": full_path,
                        "label": f"LLM {precision.upper()}",
                    })
                elif name.startswith("vit_") and name.endswith("_engine"):
                    precision = name.replace("vit_", "").replace("_engine", "")
                    vit_list.append({
                        "name": name,
                        "precision": precision,
                        "path": full_path,
                        "label": f"VIT {precision.upper()}",
                    })
        
        return jsonify({
            "base_path": base_path,
            "llm": llm_list,
            "vit": vit_list,
        })
    
    @app.route("/api/v1/config/datasets", methods=["GET"])
    def get_datasets():
        """获取可用数据集列表 (YAML预定义 + 本地目录扫描)。"""
        datasets = pipeline_config.get("datasets", {})
        dataset_list = []
        for name, cfg in datasets.items():
            dataset_list.append({
                "name": name,
                "description": cfg.get("description", name),
                "bag_count": len(cfg.get("data_paths", [])),
            })
        return jsonify({"datasets": dataset_list})
    
    @app.route("/api/v1/config/local_bags", methods=["GET"])
    def get_local_bags():
        """递归扫描本地数据集目录，返回可展开的目录树。
        
        目录结构不定深度，每个节点带 children。
        叶子节点(bag)判定: 包含 Images_resize 子目录，或无子目录。
        """
        dataset_root = pipeline_config.get("local", {}).get("dataset_root", "/VLM/03_png")
        max_depth = int(request.args.get("depth", 4))

        def scan_dir(path, depth):
            """递归扫描目录，返回节点列表。"""
            if depth <= 0 or not os.path.isdir(path):
                return []
            nodes = []
            try:
                entries = sorted(os.listdir(path))
            except OSError:
                return []
            for name in entries:
                full = os.path.join(path, name)
                if not os.path.isdir(full):
                    continue
                # 判断是否是 bag (叶子): 含 Images_resize 或无子目录
                has_images_resize = os.path.isdir(os.path.join(full, "Images_resize"))
                sub_dirs = [e for e in os.listdir(full)
                            if os.path.isdir(os.path.join(full, e))] if not has_images_resize else []
                
                if has_images_resize:
                    # 这是一个 bag，统计 Images_resize 里的图片数
                    img_dir = os.path.join(full, "Images_resize")
                    try:
                        # Images_resize 下可能还有子目录(如 camera_forward_wide)
                        img_count = 0
                        for root_d, _, files in os.walk(img_dir):
                            img_count += sum(1 for f in files if f.lower().endswith(('.png', '.jpg', '.jpeg')))
                    except OSError:
                        img_count = 0
                    nodes.append({
                        "name": name,
                        "path": full,
                        "is_bag": True,
                        "image_count": img_count,
                        "children": [],
                    })
                elif len(sub_dirs) == 0:
                    # 没有子目录也没有 Images_resize，也当作 bag
                    try:
                        img_count = sum(1 for f in os.listdir(full)
                                        if f.lower().endswith(('.png', '.jpg', '.jpeg')))
                    except OSError:
                        img_count = 0
                    nodes.append({
                        "name": name,
                        "path": full,
                        "is_bag": True,
                        "image_count": img_count,
                        "children": [],
                    })
                else:
                    # 中间目录，递归
                    children = scan_dir(full, depth - 1)
                    bag_count = sum(1 for c in children if c.get("is_bag"))
                    # 也统计孙子中的 bag
                    def count_bags(nodes_list):
                        total = 0
                        for n in nodes_list:
                            if n.get("is_bag"):
                                total += 1
                            total += count_bags(n.get("children", []))
                        return total
                    nodes.append({
                        "name": name,
                        "path": full,
                        "is_bag": False,
                        "bag_count": count_bags(children),
                        "children": children,
                    })
            return nodes

        tree = scan_dir(dataset_root, max_depth)
        return jsonify({"dataset_root": dataset_root, "tree": tree})
    
    @app.route("/api/v1/config/prompts", methods=["GET"])
    def get_prompts():
        """获取预设提示词列表。"""
        prompts = pipeline_config.get("prompts", {})
        prompt_list = []
        for key, cfg in prompts.items():
            prompt_list.append({
                "key": key,
                "name": cfg.get("name", key),
                "type": cfg.get("type", "xl"),
                "text": cfg.get("text", ""),
            })
        return jsonify({"prompts": prompt_list})
    
    @app.route("/api/v1/config/prompts", methods=["POST"])
    def add_prompt():
        """新增提示词模板。"""
        data = request.get_json()
        key = data.get("key", "").strip()
        name = data.get("name", "").strip()
        prompt_type = data.get("type", "xl")
        text = data.get("text", "").strip()
        
        if not key:
            return jsonify({"error": "提示词 key 不能为空"}), 400
        if not text:
            return jsonify({"error": "提示词内容不能为空"}), 400
        if prompt_type not in ("xl", "lrb"):
            return jsonify({"error": "type 必须是 xl 或 lrb"}), 400
        
        # 检查 key 是否已存在
        if key in pipeline_config.get("prompts", {}):
            return jsonify({"error": f"提示词 key '{key}' 已存在"}), 400
        
        # 读取配置文件并添加新提示词
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                raw_config = yaml.safe_load(f)
            
            if "prompts" not in raw_config:
                raw_config["prompts"] = {}
            
            raw_config["prompts"][key] = {
                "name": name or key,
                "type": prompt_type,
                "text": text,
            }
            
            with open(config_path, "w", encoding="utf-8") as f:
                yaml.dump(raw_config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
            
            # 更新内存中的配置
            pipeline_config["prompts"] = raw_config["prompts"]
            
            return jsonify({"success": True, "key": key, "message": f"提示词 '{key}' 已添加"})
        except Exception as e:
            return jsonify({"error": f"保存失败: {e}"}), 500

    @app.route("/api/v1/config/prompts/<string:key>", methods=["PUT"])
    def update_prompt(key):
        data = request.get_json()
        new_key = data.get("new_key", key).strip()
        name = data.get("name", "").strip()
        prompt_type = data.get("type", "xl")
        text = data.get("text", "").strip()

        if not new_key:
            return jsonify({"error": "提示词 key 不能为空"}), 400
        if not text:
            return jsonify({"error": "提示词内容不能为空"}), 400
        if prompt_type not in ("xl", "lrb"):
            return jsonify({"error": "type 必须是 xl 或 lrb"}), 400
        if key not in pipeline_config.get("prompts", {}):
            return jsonify({"error": f"提示词 key '{key}' 不存在"}), 404
        if new_key != key and new_key in pipeline_config.get("prompts", {}):
            return jsonify({"error": f"提示词 key '{new_key}' 已存在"}), 400

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                raw_config = yaml.safe_load(f)

            prompts_cfg = raw_config.get("prompts", {})
            if key not in prompts_cfg:
                return jsonify({"error": f"提示词 key '{key}' 不存在"}), 404

            prompts_cfg.pop(key)
            prompts_cfg[new_key] = {
                "name": name or new_key,
                "type": prompt_type,
                "text": text,
            }
            raw_config["prompts"] = prompts_cfg

            with open(config_path, "w", encoding="utf-8") as f:
                yaml.dump(raw_config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            pipeline_config["prompts"] = raw_config["prompts"]
            return jsonify({"success": True, "key": new_key, "message": f"提示词 '{new_key}' 已更新"})
        except Exception as e:
            return jsonify({"error": f"保存失败: {e}"}), 500

    @app.route("/api/v1/config/prompts/<string:key>", methods=["DELETE"])
    def delete_prompt(key):
        if key not in pipeline_config.get("prompts", {}):
            return jsonify({"error": f"提示词 key '{key}' 不存在"}), 404
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                raw_config = yaml.safe_load(f)

            prompts_cfg = raw_config.get("prompts", {})
            if key not in prompts_cfg:
                return jsonify({"error": f"提示词 key '{key}' 不存在"}), 404

            prompts_cfg.pop(key)
            raw_config["prompts"] = prompts_cfg
            with open(config_path, "w", encoding="utf-8") as f:
                yaml.dump(raw_config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            pipeline_config["prompts"] = raw_config["prompts"]
            return jsonify({"success": True, "message": f"提示词 '{key}' 已删除"})
        except Exception as e:
            return jsonify({"error": f"删除失败: {e}"}), 500
    
    # ---------- 任务创建接口 ----------
    
    @app.route("/api/v1/eval/create", methods=["POST"])
    def create_task():
        """创建评测任务。

        前端 POST Body:
        {
            "llm_engine": "llm_fp8_engine",
            "vit_engine": "vit_fp8_engine",
            "data_paths": ["/VLM/03_png/ShiGong/20260128/bag1", ...],
            "prompt_type": "xl",
            "prompt_text": "...",
            "bag_level": false,
            "sample_interval": 1.0,
            "sample_mode": "time",
            "timed_inference": false,
            "send_to_host": true,
            "trigger_task": true
        }

        流程:
          1. SSH 连接域控制器
          2. 检查 LLM/VIT 引擎是否在域控，缺则上传
          3. 检查 Bag 数据是否在域控，缺则上传
          4. 已有的直接写配置文件
          5. 触发 vlm_eval.py
        """
        from api_input import create_eval_task
        
        data = request.get_json()
        
        # 校验必填字段
        llm_engine = data.get("llm_engine")
        vit_engine = data.get("vit_engine")
        data_paths = data.get("data_paths", [])
        
        if not llm_engine:
            return jsonify({"error": "请选择 LLM 引擎"}), 400
        if not vit_engine:
            return jsonify({"error": "请选择 VIT 引擎"}), 400
        if not data_paths:
            return jsonify({"error": "请选择测试数据集"}), 400
        
        # 从配置获取 SSH 连接信息
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 30),
        }
        
        # DEBUG: 打印收到的 prompt 相关参数
        logger.info(f"[DEBUG] create_task received: prompt_type={data.get('prompt_type')}, prompt_key={data.get('prompt_key')}, prompt_text={data.get('prompt_text', '')[:50] if data.get('prompt_text') else None}...")
        
        result = create_eval_task(
            llm_engine=llm_engine,
            vit_engine=vit_engine,
            data_paths=data_paths,
            prompt_type=data.get("prompt_type", "xl"),
            prompt_text=data.get("prompt_text"),
            prompt_key=data.get("prompt_key"),
            bag_level=data.get("bag_level", False),
            sample_interval=data.get("sample_interval", 1.0),
            sample_mode=data.get("sample_mode", "time"),
            timed_inference=data.get("timed_inference", False),
            pipeline_config=pipeline_config,
            ssh_config=ssh_config if data.get("send_to_host", True) else None,
            send_to_host=data.get("send_to_host", True),
            trigger_task=data.get("trigger_task", True),
        )
        
        if result.get("error"):
            return jsonify(result), 500
        
        return jsonify(result)
    
    @app.route("/api/v1/eval/create_stream", methods=["POST"])
    def create_task_stream():
        """创建评测任务（流式进度返回）。

        使用 Server-Sent Events (SSE) 实时返回进度。
        每行格式: data: {"step": "...", "message": "...", "progress": 0.5}
        """
        from flask import Response
        from api_input import create_eval_task_stream
        import json as json_module
        
        data = request.get_json()
        
        # 校验必填字段
        llm_engine = data.get("llm_engine")
        vit_engine = data.get("vit_engine")
        data_paths = data.get("data_paths", [])
        
        if not llm_engine:
            return jsonify({"error": "请选择 LLM 引擎"}), 400
        if not vit_engine:
            return jsonify({"error": "请选择 VIT 引擎"}), 400
        if not data_paths:
            return jsonify({"error": "请选择测试数据集"}), 400
        
        # 从配置获取 SSH 连接信息
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 30),
        }
        
        def generate():
            for progress in create_eval_task_stream(
                llm_engine=llm_engine,
                vit_engine=vit_engine,
                data_paths=data_paths,
                prompt_type=data.get("prompt_type", "xl"),
                prompt_text=data.get("prompt_text"),
                prompt_key=data.get("prompt_key"),
                bag_level=data.get("bag_level", False),
                sample_interval=data.get("sample_interval", 1.0),
                sample_mode=data.get("sample_mode", "time"),
                max_tokens=data.get("max_tokens", 128),
                img_input=data.get("img_input", "stitching"),
                timed_inference=data.get("timed_inference", False),
                pipeline_config=pipeline_config,
                ssh_config=ssh_config if data.get("send_to_host", True) else None,
                send_to_host=data.get("send_to_host", True),
                trigger_task=data.get("trigger_task", True),
            ):
                yield f"data: {json_module.dumps(progress, ensure_ascii=False)}\n\n"
        
        return Response(generate(), mimetype='text/event-stream', headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
        })
    
    # ---------- 结果查询接口 ----------
    
    @app.route("/api/v1/results/list", methods=["GET"])
    def list_tasks():
        """列出所有任务。"""
        from api_output import list_all_tasks
        tasks = list_all_tasks()
        return jsonify({"tasks": tasks})
    
    @app.route("/api/v1/results/<task_id>/status", methods=["GET"])
    def task_status(task_id):
        """获取任务状态。"""
        from api_output import get_result_summary
        summary = get_result_summary(task_id)
        return jsonify(summary)
    
    @app.route("/api/v1/results/<task_id>/metrics", methods=["GET"])
    def task_metrics(task_id):
        """获取任务指标。"""
        from api_output import load_metrics
        metrics = load_metrics(task_id)
        return jsonify({"task_id": task_id, "metrics": metrics})
    
    @app.route("/api/v1/results/<task_id>/process", methods=["POST"])
    def process_task(task_id):
        """手动触发后处理：下载结果 → 合并标注 → 评测指标 → [可选]Bag统计。"""
        from api_output import run_postprocess
        
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 30),
        }
        
        # 从请求体或查询参数获取可选项
        data = request.get_json(silent=True) or {}
        run_bag_stats = data.get("run_bag_stats", False)
        
        result = run_postprocess(
            task_id, ssh_config, pipeline_config,
            run_bag_stats=run_bag_stats,
        )
        status_code = 200 if result.get("success") else 202
        return jsonify(result), status_code
    
    @app.route("/api/v1/results/<task_id>/process_stream", methods=["POST"])
    def process_task_stream(task_id):
        """手动触发后处理（流式进度返回）。

        使用 Server-Sent Events (SSE) 实时返回进度。
        """
        from flask import Response
        from api_output import run_postprocess_stream
        import json as json_module

        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 30),
        }

        data = request.get_json(silent=True) or {}
        run_bag_stats = data.get("run_bag_stats", False)

        def generate():
            for progress in run_postprocess_stream(
                task_id, ssh_config, pipeline_config,
                run_bag_stats=run_bag_stats,
            ):
                yield f"data: {json_module.dumps(progress, ensure_ascii=False)}\n\n"

        return Response(generate(), mimetype='text/event-stream', headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
        })
    
    @app.route("/api/v1/results/<task_id>/progress", methods=["GET"])
    def inference_progress(task_id):
        """获取推理任务实时进度（SSH读取域控日志）。"""
        from api_output import get_inference_progress
        
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 15),
        }
        
        lines = request.args.get("lines", 50, type=int)
        result = get_inference_progress(task_id, ssh_config, pipeline_config, log_lines=lines)
        return jsonify(result)
    
    @app.route("/api/v1/results/<task_id>/stop", methods=["POST"])
    def stop_task(task_id):
        """停止正在运行的推理任务。"""
        from api_output import stop_task as do_stop_task
        
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 15),
        }
        
        result = do_stop_task(task_id, ssh_config, pipeline_config)
        status_code = 200 if result.get("success") else 400
        return jsonify(result), status_code

    @app.route("/api/v1/results/<task_id>/delete", methods=["POST"])
    def delete_task(task_id):
        """删除任务目录，可选先停止任务。"""
        from api_output import delete_task as do_delete_task

        data = request.get_json(silent=True) or {}
        force_stop = bool(data.get("force_stop", True))

        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 15),
        }

        result = do_delete_task(task_id, ssh_config, pipeline_config, force_stop=force_stop)
        status_code = 200 if result.get("success") else 400
        return jsonify(result), status_code
    
    @app.route("/api/v1/results/<task_id>/download", methods=["GET"])
    def download_package(task_id):
        """下载结果包。"""
        from api_output import package_results
        result = package_results(task_id)
        if result.package_path and os.path.exists(result.package_path):
            return send_file(result.package_path, as_attachment=True)
        return jsonify({"error": "结果包不存在"}), 404
    
    # ---------- RosBag 图片提取接口 ----------
    
    @app.route("/api/v1/rosbag/extract", methods=["POST"])
    def create_extract_task():
        """创建 RosBag 图片提取任务。"""
        from api_rosbag import create_extract_task as do_create_extract
        
        data = request.get_json()
        mode = data.get("mode", "single")
        path = data.get("path", "")
        
        if not path:
            return jsonify({"error": "请选择 bag 路径"}), 400
        if mode not in ("single", "batch"):
            return jsonify({"error": "mode 必须是 single 或 batch"}), 400
        
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 30),
        }
        
        result = do_create_extract(mode, path, ssh_config, pipeline_config)
        status_code = 200 if result.get("success") else 500
        return jsonify(result), status_code
    
    @app.route("/api/v1/rosbag/extract/<task_id>/progress", methods=["GET"])
    def get_extract_progress(task_id):
        """获取 RosBag 提取任务进度。"""
        from api_rosbag import get_extract_progress as do_get_progress
        
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 15),
        }
        
        lines = request.args.get("lines", 100, type=int)
        result = do_get_progress(task_id, ssh_config, pipeline_config, log_lines=lines)
        return jsonify(result)
    
    @app.route("/api/v1/rosbag/extract/<task_id>/stop", methods=["POST"])
    def stop_extract_task(task_id):
        """停止 RosBag 提取任务。"""
        from api_rosbag import stop_extract_task as do_stop_extract
        
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 15),
        }
        
        result = do_stop_extract(task_id, ssh_config, pipeline_config)
        status_code = 200 if result.get("success") else 400
        return jsonify(result), status_code
    
    # ---------- 健康检查 ----------
    
    @app.route("/api/v1/health", methods=["GET"])
    def health_check():
        """健康检查接口。"""
        return jsonify({"status": "ok", "version": "1.0.0"})
    
    # ---------- 域控空间管理接口 ----------
    
    @app.route("/api/v1/storage/space", methods=["GET"])
    def get_storage_space():
        """查询域控存储空间。"""
        from api_storage import query_remote_space
        from modules.ssh_executor import SSHExecutor
        
        ssh_cfg = pipeline_config.get("ssh", {})
        remote_cfg = pipeline_config.get("remote", {})
        remote_data_root = remote_cfg.get("data_root", "/opt/update/vlm_bag")
        
        try:
            ssh = SSHExecutor(
                host=ssh_cfg.get("host", ""),
                port=ssh_cfg.get("port", 22),
                username=ssh_cfg.get("username", "root"),
                password=ssh_cfg.get("password", ""),
                timeout=ssh_cfg.get("timeout", 30),
            )
            ssh.connect()
            result = query_remote_space(ssh, remote_data_root)
            ssh.close()
            return jsonify(result)
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    
    @app.route("/api/v1/storage/cleanup", methods=["POST"])
    def cleanup_storage():
        """删除域控指定数据。"""
        from api_storage import cleanup_remote_data
        from modules.ssh_executor import SSHExecutor
        
        data = request.get_json()
        paths = data.get("paths", [])
        dry_run = data.get("dry_run", False)
        
        if not paths:
            return jsonify({"error": "请指定要删除的路径"}), 400
        
        ssh_cfg = pipeline_config.get("ssh", {})
        
        try:
            ssh = SSHExecutor(
                host=ssh_cfg.get("host", ""),
                port=ssh_cfg.get("port", 22),
                username=ssh_cfg.get("username", "root"),
                password=ssh_cfg.get("password", ""),
                timeout=ssh_cfg.get("timeout", 30),
            )
            ssh.connect()
            result = cleanup_remote_data(ssh, paths, dry_run=dry_run)
            ssh.close()
            return jsonify(result)
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    
    @app.route("/api/v1/storage/bags", methods=["GET"])
    def list_storage_bags():
        """列出域控数据目录中的所有 Bag。"""
        from api_storage import list_remote_bags
        from modules.ssh_executor import SSHExecutor
        
        ssh_cfg = pipeline_config.get("ssh", {})
        remote_cfg = pipeline_config.get("remote", {})
        remote_data_root = remote_cfg.get("data_root", "/opt/update/vlm_bag")
        
        try:
            ssh = SSHExecutor(
                host=ssh_cfg.get("host", ""),
                port=ssh_cfg.get("port", 22),
                username=ssh_cfg.get("username", "root"),
                password=ssh_cfg.get("password", ""),
                timeout=ssh_cfg.get("timeout", 30),
            )
            ssh.connect()
            result = list_remote_bags(ssh, remote_data_root)
            ssh.close()
            bags = result.get("bags", [])
            result["bag_count"] = len(bags)
            result["status"] = "empty" if len(bags) == 0 else "success"
            result["message"] = "域控目录为空" if len(bags) == 0 else f"获取成功，共 {len(bags)} 个 Bag"
            result["request_meta"] = {
                "endpoint": "/api/v1/storage/bags",
                "method": "GET",
                "remote_data_root": remote_data_root,
            }
            return jsonify(result)
        except Exception as e:
            return jsonify({
                "path": remote_data_root,
                "bags": [],
                "bag_count": 0,
                "total_size_gb": 0,
                "status": "error",
                "error": str(e),
                "message": f"获取域控 Bag 列表失败: {e}",
                "request_meta": {
                    "endpoint": "/api/v1/storage/bags",
                    "method": "GET",
                    "remote_data_root": remote_data_root,
                }
            }), 500
    
    @app.route("/api/v1/storage/bags/delete", methods=["POST"])
    def delete_storage_bags():
        """删除域控数据目录中的指定 Bag。"""
        from api_storage import cleanup_remote_data
        from modules.ssh_executor import SSHExecutor
        
        data = request.get_json()
        bag_names = data.get("bags", [])
        
        if not bag_names:
            return jsonify({"error": "请指定要删除的 Bag"}), 400
        
        ssh_cfg = pipeline_config.get("ssh", {})
        remote_cfg = pipeline_config.get("remote", {})
        remote_data_root = remote_cfg.get("data_root", "/opt/update/vlm_bag")
        
        # 构建完整路径
        paths = [f"{remote_data_root}/{name}" for name in bag_names]
        
        try:
            ssh = SSHExecutor(
                host=ssh_cfg.get("host", ""),
                port=ssh_cfg.get("port", 22),
                username=ssh_cfg.get("username", "root"),
                password=ssh_cfg.get("password", ""),
                timeout=ssh_cfg.get("timeout", 30),
            )
            ssh.connect()
            result = cleanup_remote_data(ssh, paths, dry_run=False)
            ssh.close()
            return jsonify(result)
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    
    # ---------- 批量任务调度接口 ----------
    
    @app.route("/api/v1/batch/preview", methods=["POST"])
    def preview_batch():
        """预览批量任务分批方案。"""
        from api_batch import preview_batch_plan
        
        data = request.get_json()
        bags = data.get("bags", [])
        prompts = data.get("prompts", [])
        llm_engines = data.get("llm_engines", [])
        vit_engines = data.get("vit_engines", [])
        img_input = data.get("img_input", "stitching")
        if img_input not in ["stitching", "front_wide", "front_far"]:
            return jsonify({"error": "图像输入模式非法"}), 400
        
        if not bags:
            return jsonify({"error": "请选择 Bag"}), 400
        if not prompts:
            return jsonify({"error": "请选择提示词"}), 400
        
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 30),
        }
        
        result = preview_batch_plan(
            bags=bags,
            prompts=prompts,
            llm_engines=llm_engines,
            vit_engines=vit_engines,
            img_input=img_input,
            batch_strategy=data.get("batch_strategy", "by_space"),
            bags_per_batch=data.get("bags_per_batch", 10),
            reserve_space_gb=data.get("reserve_space_gb", 5.0),
            ssh_config=ssh_config,
            pipeline_config=pipeline_config,
        )
        return jsonify(result)
    
    @app.route("/api/v1/batch/create", methods=["POST"])
    def create_batch():
        """创建批量任务队列。"""
        from api_batch import create_batch_queue, start_batch_execution
        
        data = request.get_json()
        llm_engine = data.get("llm_engine")
        vit_engine = data.get("vit_engine")
        img_input = data.get("img_input", "stitching")
        if img_input not in ["stitching", "front_wide", "front_far"]:
            return jsonify({"error": "图像输入模式非法"}), 400
        llm_engines = data.get("llm_engines", []) or ([] if not llm_engine else [llm_engine])
        vit_engines = data.get("vit_engines", []) or ([] if not vit_engine else [vit_engine])
        if not llm_engine and llm_engines:
            llm_engine = llm_engines[0]
        if not vit_engine and vit_engines:
            vit_engine = vit_engines[0]
        bags = data.get("bags", [])
        prompts = data.get("prompts", [])
        
        if not llm_engines:
            return jsonify({"error": "请选择 LLM 引擎"}), 400
        if not vit_engines:
            return jsonify({"error": "请选择 VIT 引擎"}), 400
        if not bags:
            return jsonify({"error": "请选择 Bag"}), 400
        if not prompts:
            return jsonify({"error": "请选择提示词"}), 400
        
        ssh_cfg = pipeline_config.get("ssh", {})
        ssh_config = {
            "host": ssh_cfg.get("host", ""),
            "port": ssh_cfg.get("port", 22),
            "username": ssh_cfg.get("username", "root"),
            "password": ssh_cfg.get("password", ""),
            "timeout": ssh_cfg.get("timeout", 30),
        }
        
        # 创建队列
        result = create_batch_queue(
            llm_engine=llm_engine,
            vit_engine=vit_engine,
            llm_engines=llm_engines,
            vit_engines=vit_engines,
            img_input=img_input,
            bags=bags,
            prompts=prompts,
            batch_strategy=data.get("batch_strategy", "by_space"),
            bags_per_batch=data.get("bags_per_batch", 10),
            reserve_space_gb=data.get("reserve_space_gb", 5.0),
            auto_cleanup=data.get("auto_cleanup", True),
            auto_postprocess=data.get("auto_postprocess", False),
            ssh_config=ssh_config,
            pipeline_config=pipeline_config,
        )
        
        # 自动启动执行
        if data.get("auto_start", True) and result.get("batch_id"):
            start_result = start_batch_execution(
                result["batch_id"],
                ssh_config,
                pipeline_config,
            )
            result["started"] = start_result.get("success", False)
        
        return jsonify(result)
    
    @app.route("/api/v1/batch/list", methods=["GET"])
    def list_batches():
        """列出所有批量任务队列。"""
        from modules.batch_queue import list_batch_queues
        queues = list_batch_queues()
        return jsonify({"batches": queues})
    
    @app.route("/api/v1/batch/<batch_id>/status", methods=["GET"])
    def batch_status(batch_id):
        """获取批量任务详细状态。"""
        from api_batch import get_batch_status
        result = get_batch_status(batch_id)
        # 只有当 error 有具体错误信息时才返回 404
        if result.get("error") and "队列不存在" in str(result.get("error", "")):
            return jsonify(result), 404
        return jsonify(result)
    
    @app.route("/api/v1/batch/<batch_id>/progress", methods=["GET"])
    def batch_progress(batch_id):
        """获取批量任务进度。"""
        from api_batch import get_batch_progress
        result = get_batch_progress(batch_id)
        if "error" in result:
            return jsonify(result), 404
        return jsonify(result)
    
    @app.route("/api/v1/batch/<batch_id>/control", methods=["POST"])
    def control_batch(batch_id):
        """控制批量任务（暂停/继续/取消）。"""
        from api_batch import control_batch_queue, start_batch_execution
        
        data = request.get_json()
        action = data.get("action", "")
        
        if action not in ("pause", "resume", "cancel"):
            return jsonify({"error": "action 必须是 pause/resume/cancel"}), 400
        
        result = control_batch_queue(batch_id, action)
        
        # 如果是恢复执行，需要重启执行线程
        if action == "resume" and result.get("need_restart"):
            ssh_cfg = pipeline_config.get("ssh", {})
            ssh_config = {
                "host": ssh_cfg.get("host", ""),
                "port": ssh_cfg.get("port", 22),
                "username": ssh_cfg.get("username", "root"),
                "password": ssh_cfg.get("password", ""),
                "timeout": ssh_cfg.get("timeout", 30),
            }
            start_result = start_batch_execution(batch_id, ssh_config, pipeline_config)
            result["restarted"] = start_result.get("success", False)
        
        status_code = 200 if result.get("success") else 400
        return jsonify(result), status_code
    
    return app


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="VLM 评测系统 API 服务器")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址 (默认: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5000, help="监听端口 (默认: 5000)")
    parser.add_argument("--debug", action="store_true", help="启用调试模式")
    parser.add_argument("--config", default="config/pipeline_config.yaml", help="配置文件路径")
    
    args = parser.parse_args()
    
    app = create_app(args.config)
    if app:
        print(f"VLM 评测系统 API 服务器启动中...")
        print(f"监听地址: http://{args.host}:{args.port}")
        print(f"API 文档: http://{args.host}:{args.port}/api/v1/health")
        app.run(host=args.host, port=args.port, debug=args.debug)
    else:
        print("无法启动服务器，请检查依赖是否已安装")
        sys.exit(1)


if __name__ == "__main__":
    main()
