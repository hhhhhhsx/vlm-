#!/usr/bin/env python3
"""停止所有任务并清除记录。"""
import paramiko
import json

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 1. 获取所有批量任务
print("=== 获取批量任务列表 ===")
_, stdout, _ = ssh.exec_command("curl -s http://localhost:5000/api/v1/batch/list")
data = json.loads(stdout.read().decode())
batches = data.get("batches", [])
print(f"找到 {len(batches)} 个批量任务")

# 2. 取消所有运行中的批量任务
for batch in batches:
    batch_id = batch["batch_id"]
    status = batch["status"]
    if status in ["running", "paused", "created"]:
        print(f"取消批量任务: {batch_id} (状态: {status})")
        _, stdout, _ = ssh.exec_command(f'curl -s -X POST -H "Content-Type: application/json" -d \'{{"action":"cancel"}}\' http://localhost:5000/api/v1/batch/{batch_id}/control')
        result = stdout.read().decode()
        print(f"  结果: {result}")

# 3. 停止域控上运行的推理进程
print("\n=== 停止域控推理进程 ===")
_, stdout, _ = ssh.exec_command("ssh root@172.31.251.38 'pkill -f vlm_eval.py' 2>&1")
print(stdout.read().decode().strip() or "已停止")

# 4. 清除批量任务队列文件
print("\n=== 清除批量任务队列 ===")
_, stdout, _ = ssh.exec_command("rm -rf /home/im/vlm_eval/batch_queues/*.json && echo '已清除'")
print(stdout.read().decode().strip())

# 5. 清除结果记录
print("\n=== 清除结果记录 ===")
_, stdout, _ = ssh.exec_command("rm -rf /home/im/vlm_eval/results/* && echo '已清除'")
print(stdout.read().decode().strip())

# 6. 清除配置文件
print("\n=== 清除配置文件 ===")
_, stdout, _ = ssh.exec_command("rm -rf /home/im/vlm_eval/configs/*.json && echo '已清除'")
print(stdout.read().decode().strip())

# 7. 清除域控上的数据
print("\n=== 清除域控数据 ===")
_, stdout, _ = ssh.exec_command("ssh root@172.31.251.38 'rm -rf /opt/update/vlm_bag/* 2>/dev/null; echo 已清除'")
print(stdout.read().decode().strip())

print("\n=== 完成 ===")
ssh.close()
