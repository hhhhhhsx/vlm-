#!/usr/bin/env python3
"""快速部署更新文件到Ubuntu并重启服务。

用法:
    python quick_deploy.py              # 部署代码（不含配置文件）
    python quick_deploy.py --with-config  # 部署代码 + 配置文件
"""
import paramiko, os, time, sys

HOST = "10.182.99.70"
USER = "im"
PASS = " "
REMOTE = "/home/im/vlm_eval"
LOCAL = os.path.dirname(os.path.abspath(__file__))

FILES = [
    "api_server.py",
    "api_input.py",
    "api_output.py",
    "api_rosbag.py",
    "api_storage.py",
    "api_batch.py",
    # 后处理脚本
    "json_to_excel.py",
    "bag_true_false_stats.py",
    "merge_human_labels.py",
    "label_to_bool.py",
    "label_to_bool_bag_level.py",
    "metrics_eval.py",
    "latency_stats.py",
    # Bag 图片提取脚本
    "exact_bag_png_mutil_process_slave01.py",
    # 模块
    "modules/__init__.py",
    "modules/ssh_executor.py",
    "modules/postprocessor.py",
    "modules/storage_calculator.py",
    "modules/batch_queue.py",
    # 配置文件不自动部署，避免覆盖服务器上新增的提示词
    # 如需更新配置，请手动上传或使用: python quick_deploy.py --with-config
    # 前端
    "vlm_eval_dashboard/index.html",
    "vlm_eval_dashboard/js/config.js",
    "vlm_eval_dashboard/js/api.js",
    "vlm_eval_dashboard/js/app.js",
    "vlm_eval_dashboard/js/chart.js",
    "vlm_eval_dashboard/js/batch_scheduler.js",
    "vlm_eval_dashboard/css/style.css",
]

# 如果指定 --with-config，则包含配置文件
if "--with-config" in sys.argv:
    FILES.append("config/pipeline_config.yaml")
    print("注意: 将同时部署配置文件，这会覆盖服务器上的提示词！\n")

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# Kill old
ssh.exec_command("pkill -f 'python.*api_server'")
time.sleep(2)

# Upload
sftp = ssh.open_sftp()
# 确保远程子目录存在
for d in ["modules", "config", "vlm_eval_dashboard", "vlm_eval_dashboard/js", "vlm_eval_dashboard/css", "batch_queues"]:
    try:
        sftp.stat(f"{REMOTE}/{d}")
    except FileNotFoundError:
        sftp.mkdir(f"{REMOTE}/{d}")
        print(f"MKDIR: {d}")
for f in FILES:
    local_path = os.path.join(LOCAL, f)
    if os.path.exists(local_path):
        sftp.put(local_path, f"{REMOTE}/{f}")
        print(f"OK: {f}")
sftp.close()

# Restart
ssh.exec_command(f"cd {REMOTE} && nohup python3 api_server.py --host 0.0.0.0 --port 5000 > /tmp/vlm_api.log 2>&1 &")
time.sleep(3)

# Verify
_, stdout, _ = ssh.exec_command("curl -s http://localhost:5000/api/v1/config/modules")
print(f"\nModules API: {stdout.read().decode().strip()}")

_, stdout, _ = ssh.exec_command("curl -s http://localhost:5000/api/v1/health")
print(f"Health: {stdout.read().decode().strip()}")

ssh.close()
print("\nDone!")
