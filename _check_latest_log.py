#!/usr/bin/env python3
"""检查最新 API 日志。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 查看最新日志
print("=== 最新 API 日志（最后30行）===")
_, stdout, _ = ssh.exec_command("tail -30 /tmp/vlm_api.log")
print(stdout.read().decode().strip())

ssh.close()
