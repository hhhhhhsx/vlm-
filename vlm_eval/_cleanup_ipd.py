#!/usr/bin/env python3
"""通过Ubuntu服务器清理域控数据。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 使用 Python 脚本在 Ubuntu 上执行域控清理
cleanup_script = '''
import paramiko
import yaml

# 读取配置
with open("/home/im/vlm_eval/config/pipeline_config.yaml", "r") as f:
    config = yaml.safe_load(f)

ssh_cfg = config.get("ssh", {})
print(f"域控: {ssh_cfg.get('host')}:{ssh_cfg.get('port')}")

ipd = paramiko.SSHClient()
ipd.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ipd.connect(
    hostname=ssh_cfg.get("host"),
    port=ssh_cfg.get("port", 22),
    username=ssh_cfg.get("username"),
    password=ssh_cfg.get("password"),
    timeout=30
)

# 停止推理进程
_, stdout, _ = ipd.exec_command("pkill -f vlm_eval.py 2>&1; echo 'Stopped'")
print(f"停止进程: {stdout.read().decode().strip()}")

# 清理数据
_, stdout, _ = ipd.exec_command("rm -rf /opt/update/vlm_bag/* 2>/dev/null; du -sh /opt/update/vlm_bag/ 2>&1")
print(f"清理数据: {stdout.read().decode().strip()}")

ipd.close()
print("完成")
'''

# 写入临时脚本
_, stdout, _ = ssh.exec_command(f"cat > /tmp/cleanup_ipd.py << 'EOF'\n{cleanup_script}\nEOF")
stdout.read()

# 执行脚本
print("=== 执行域控清理 ===")
_, stdout, stderr = ssh.exec_command("cd /home/im/vlm_eval && python3 /tmp/cleanup_ipd.py")
print(stdout.read().decode())
err = stderr.read().decode()
if err:
    print(f"错误: {err}")

ssh.close()
