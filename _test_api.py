#!/usr/bin/env python3
"""直接在服务器上测试批量状态 API。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 直接在服务器上调用 API
print("=== 测试批量状态 API ===")
_, stdout, stderr = ssh.exec_command("curl -s http://localhost:5000/api/v1/batch/batch_20260303_102222/status | head -100")
out = stdout.read().decode().strip()
err = stderr.read().decode().strip()
print(f"stdout: {out[:500] if out else '(empty)'}")
print(f"stderr: {err[:200] if err else '(empty)'}")

ssh.close()
