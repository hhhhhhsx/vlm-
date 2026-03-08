#!/usr/bin/env python3
"""详细检查 Ubuntu 服务器网络配置。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 检查 iptables
print("=== iptables INPUT 规则 ===")
_, stdout, stderr = ssh.exec_command("sudo iptables -L INPUT -n -v 2>&1")
print(stdout.read().decode().strip())
print(stderr.read().decode().strip())

# 检查 ufw
print("\n=== ufw 状态 ===")
_, stdout, _ = ssh.exec_command("sudo ufw status verbose 2>&1")
print(stdout.read().decode().strip())

# 检查网络接口
print("\n=== 网络接口 ===")
_, stdout, _ = ssh.exec_command("ip addr show | grep -E '(inet |link)'")
print(stdout.read().decode().strip())

# 尝试从服务器访问自己的 5000 端口
print("\n=== 从服务器内部测试 ===")
_, stdout, _ = ssh.exec_command("curl -s http://10.182.99.70:5000/api/v1/health")
print(stdout.read().decode().strip())

ssh.close()
