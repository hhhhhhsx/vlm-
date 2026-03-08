#!/usr/bin/env python3
"""部署定时清理任务到 Ubuntu 服务器。"""
import paramiko

HOST = "10.182.99.70"
USER = "im"
PASS = " "

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, username=USER, password=PASS, timeout=10)

# 1. 上传清理脚本
print("=== 上传清理脚本 ===")
with open("daily_cleanup.py", "r", encoding="utf-8") as f:
    script_content = f.read()

# 创建日志目录
_, stdout, _ = ssh.exec_command("mkdir -p /home/im/vlm_eval/logs")
stdout.read()

# 写入脚本
_, stdout, _ = ssh.exec_command(f"cat > /home/im/vlm_eval/daily_cleanup.py << 'SCRIPT_EOF'\n{script_content}\nSCRIPT_EOF")
stdout.read()

# 设置执行权限
_, stdout, _ = ssh.exec_command("chmod +x /home/im/vlm_eval/daily_cleanup.py")
stdout.read()
print("脚本已上传")

# 2. 设置 cron 定时任务（每天早上9点执行）
print("\n=== 设置 cron 定时任务 ===")
cron_job = "0 9 * * * cd /home/im/vlm_eval && /usr/bin/python3 daily_cleanup.py >> /home/im/vlm_eval/logs/cron.log 2>&1"

# 获取当前 crontab
_, stdout, _ = ssh.exec_command("crontab -l 2>/dev/null")
current_cron = stdout.read().decode()

# 检查是否已存在该任务
if "daily_cleanup.py" in current_cron:
    print("定时任务已存在，更新中...")
    # 移除旧的任务
    lines = [l for l in current_cron.split('\n') if 'daily_cleanup.py' not in l]
    current_cron = '\n'.join(lines)

# 添加新任务
new_cron = current_cron.strip() + '\n' + cron_job + '\n'
_, stdout, _ = ssh.exec_command(f"echo '{new_cron}' | crontab -")
stdout.read()

# 验证
_, stdout, _ = ssh.exec_command("crontab -l | grep daily_cleanup")
result = stdout.read().decode().strip()
print(f"已设置: {result}")

print("\n=== 完成 ===")
print("定时清理任务将在每天早上 9:00 执行")
print("保留规则: 保留前一天9点到今天9点之间的记录")

ssh.close()
