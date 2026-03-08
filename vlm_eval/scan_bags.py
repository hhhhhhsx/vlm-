#!/usr/bin/env python3
"""扫描 /VLM/03_png 两级目录结构。"""
import paramiko

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect("10.182.99.70", username="im", password=" ", timeout=10)

# 列出第一级(场景)和第二级(bag)
_, stdout, _ = ssh.exec_command("find /VLM/03_png -mindepth 1 -maxdepth 2 -type d | sort | head -50")
print(stdout.read().decode().strip())

print("\n=== 统计每个场景下的bag数量 ===")
_, stdout, _ = ssh.exec_command("for d in /VLM/03_png/*/; do echo \"$(basename $d): $(ls -d $d*/ 2>/dev/null | wc -l) bags\"; done")
print(stdout.read().decode().strip())

print("\n=== 查看ShiGong下的子目录(前5个) ===")
_, stdout, _ = ssh.exec_command("ls -d /VLM/03_png/ShiGong/*/ 2>/dev/null | head -5")
print(stdout.read().decode().strip())

ssh.close()
