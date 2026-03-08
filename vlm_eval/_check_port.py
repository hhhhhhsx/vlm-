#!/usr/bin/env python3
"""检查 Ubuntu 服务器端口状态。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 检查 API 服务进程
print("=== API 服务进程 ===")
_, stdout, _ = ssh.exec_command("ps aux | grep api_server | grep -v grep")
print(stdout.read().decode().strip() or "(无进程)")

# 检查端口监听
print("\n=== 端口 5000 监听状态 ===")
_, stdout, _ = ssh.exec_command("ss -tlnp | grep 5000")
print(stdout.read().decode().strip() or "(未监听)")

# 检查防火墙
print("\n=== 防火墙状态 ===")
_, stdout, _ = ssh.exec_command("sudo ufw status 2>/dev/null || sudo iptables -L INPUT -n 2>/dev/null | head -20")
print(stdout.read().decode().strip())

# 本地测试 API
print("\n=== 本地 API 测试 ===")
_, stdout, _ = ssh.exec_command("curl -s http://127.0.0.1:5000/api/v1/health")
print(stdout.read().decode().strip())

# 检查日志
print("\n=== API 启动日志（最近20行）===")
_, stdout, _ = ssh.exec_command("tail -20 /tmp/vlm_api.log")
print(stdout.read().decode().strip())

ssh.close()
