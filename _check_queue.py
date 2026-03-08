#!/usr/bin/env python3
"""检查批量队列文件状态。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 查看 batch_queues 目录
print("=== batch_queues 目录内容 ===")
_, stdout, _ = ssh.exec_command("ls -la /home/im/vlm_eval/batch_queues/ 2>&1")
print(stdout.read().decode().strip())

# 检查具体文件内容
print("\n=== 队列文件内容检查 ===")
_, stdout, _ = ssh.exec_command("for f in /home/im/vlm_eval/batch_queues/*.json; do echo \"=== $f ===\"; head -5 \"$f\" 2>&1; echo '...'; done")
print(stdout.read().decode().strip())

ssh.close()
