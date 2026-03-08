#!/usr/bin/env python3
"""测试批量状态 API 返回码。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

print("=== 测试 batch status API ===")
_, stdout, stderr = ssh.exec_command('curl -s -o /dev/null -w "%{http_code}" http://localhost:5000/api/v1/batch/batch_20260303_103101/status')
http_code = stdout.read().decode().strip()
err = stderr.read().decode().strip()
print(f"HTTP Code: {http_code}")
if err:
    print(f"Error: {err}")

ssh.close()
