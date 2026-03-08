#!/usr/bin/env python3
"""扫描Ubuntu modules目录结构。"""
import paramiko

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect("10.182.99.70", username="im", password=" ", timeout=10)

# 查看modules目录
cmds = [
    "ls -la /home/im/vlm_eval_ubuntu/modules/",
    "ls -la /home/im/vlm_eval_ubuntu/modules/llm/ 2>/dev/null || echo 'no llm dir'",
    "ls -la /home/im/vlm_eval_ubuntu/modules/vit/ 2>/dev/null || echo 'no vit dir'",
    "find /home/im/vlm_eval_ubuntu/modules/ -maxdepth 3 -type d",
    "find /home/im/vlm_eval_ubuntu/modules/ -maxdepth 3 -type f -name '*.engine' -o -name '*.plan' -o -name '*.so' | head -30",
]

for cmd in cmds:
    print(f"\n=== {cmd} ===")
    _, stdout, stderr = ssh.exec_command(cmd)
    out = stdout.read().decode().strip()
    err = stderr.read().decode().strip()
    if out: print(out)
    if err: print(f"STDERR: {err}")

ssh.close()
