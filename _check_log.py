#!/usr/bin/env python3
"""检查 API 服务日志。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 查看 API 日志
print("=== API 服务日志（最近50行）===")
_, stdout, _ = ssh.exec_command("tail -50 /tmp/vlm_api.log")
print(stdout.read().decode().strip())

ssh.close()
