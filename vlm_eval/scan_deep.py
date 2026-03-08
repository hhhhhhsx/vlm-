#!/usr/bin/env python3
"""深层扫描 /VLM/03_png 目录结构。"""
import paramiko

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect("10.182.99.70", username="im", password=" ", timeout=10)

# ShiGong/20260128 下有多少子目录
print("=== ShiGong/20260128 子目录数量 ===")
_, stdout, _ = ssh.exec_command("ls -d /VLM/03_png/ShiGong/20260128/*/ 2>/dev/null | wc -l")
print(stdout.read().decode().strip())

print("\n=== ShiGong/20260128 前5个子目录 ===")
_, stdout, _ = ssh.exec_command("ls -d /VLM/03_png/ShiGong/20260128/*/ 2>/dev/null | head -5")
print(stdout.read().decode().strip())

# 检查这些子目录里是否有图片
print("\n=== ShiGong/20260128 第一个子目录内容 ===")
_, stdout, _ = ssh.exec_command("first=$(ls -d /VLM/03_png/ShiGong/20260128/*/ 2>/dev/null | head -1); echo $first; ls $first | head -10; echo '...'; ls $first | wc -l")
print(stdout.read().decode().strip())

# KaoBian/0130 下
print("\n=== KaoBian/0130 子目录数量 ===")
_, stdout, _ = ssh.exec_command("ls -d /VLM/03_png/KaoBian/0130/*/ 2>/dev/null | wc -l")
print(stdout.read().decode().strip())

print("\n=== KaoBian/0202 子目录数量 ===")
_, stdout, _ = ssh.exec_command("ls -d /VLM/03_png/KaoBian/0202/*/ 2>/dev/null | wc -l")
print(stdout.read().decode().strip())

# TuanWu 第一个子目录下面还有子目录吗
print("\n=== TuanWu 第一个bag内容 ===")
_, stdout, _ = ssh.exec_command("first=$(ls -d /VLM/03_png/TuanWu/*/ 2>/dev/null | head -1); echo $first; ls $first 2>/dev/null | head -5; echo '---dirs:'; ls -d $first*/ 2>/dev/null | wc -l; echo '---files:'; ls -f $first 2>/dev/null | wc -l")
print(stdout.read().decode().strip())

# 每个场景下每个子目录的子目录数量概览
print("\n=== 完整结构概览 ===")
_, stdout, _ = ssh.exec_command("""
for scene in /VLM/03_png/*/; do
    sname=$(basename "$scene")
    for sub in "$scene"*/; do
        subname=$(basename "$sub")
        subdirs=$(ls -d "$sub"*/ 2>/dev/null | wc -l)
        files=$(find "$sub" -maxdepth 1 -type f -name '*.png' -o -name '*.jpg' 2>/dev/null | wc -l)
        echo "$sname/$subname -> $subdirs subdirs, $files images"
    done
done
""")
print(stdout.read().decode().strip())

ssh.close()
