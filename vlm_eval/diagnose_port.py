#!/usr/bin/env python3
"""诊断并修复Ubuntu端口访问问题。"""
import paramiko
import time

UBUNTU_HOST = "10.182.99.70"
UBUNTU_USER = "im"
UBUNTU_PASS = " "

def run_cmd(ssh, cmd, timeout=10):
    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode().strip()
    err = stderr.read().decode().strip()
    return out, err

def main():
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(UBUNTU_HOST, username=UBUNTU_USER, password=UBUNTU_PASS, timeout=10)
    print("SSH connected")

    # 1. 检查进程
    print("\n=== 1. 检查api_server进程 ===")
    out, _ = run_cmd(ssh, "ps aux | grep api_server | grep -v grep")
    print(out if out else "No process found")

    # 2. 检查端口监听
    print("\n=== 2. 检查端口监听 ===")
    out, _ = run_cmd(ssh, "ss -tlnp | grep 5000")
    print(out if out else "Port 5000 not listening")

    # 3. 本地curl测试
    print("\n=== 3. 本地curl测试 ===")
    out, _ = run_cmd(ssh, "curl -s http://127.0.0.1:5000/api/v1/health")
    print(f"localhost: {out}")
    out, _ = run_cmd(ssh, "curl -s http://0.0.0.0:5000/api/v1/health")
    print(f"0.0.0.0: {out}")

    # 4. 检查ufw防火墙
    print("\n=== 4. 检查ufw防火墙 ===")
    out, err = run_cmd(ssh, "sudo ufw status 2>&1")
    print(f"ufw: {out} {err}")

    # 5. 检查iptables
    print("\n=== 5. 检查iptables ===")
    out, err = run_cmd(ssh, "sudo iptables -L INPUT -n --line-numbers 2>&1")
    print(f"iptables INPUT:\n{out[:1000]}")
    
    out, err = run_cmd(ssh, "sudo iptables -L FORWARD -n --line-numbers 2>&1")
    print(f"\niptables FORWARD:\n{out[:500]}")

    # 6. 尝试开放端口
    print("\n=== 6. 尝试开放端口5000 ===")
    # 方式1: ufw
    out, err = run_cmd(ssh, "sudo ufw allow 5000/tcp 2>&1")
    print(f"ufw allow 5000: {out} {err}")
    
    # 方式2: iptables
    out, err = run_cmd(ssh, "sudo iptables -I INPUT -p tcp --dport 5000 -j ACCEPT 2>&1")
    print(f"iptables accept 5000: {out} {err}")

    # 7. 检查网络接口IP
    print("\n=== 7. 网络接口 ===")
    out, _ = run_cmd(ssh, "ip addr show | grep 'inet ' | grep -v '127.0.0.1'")
    print(out)

    # 8. 再次检查端口是否监听在0.0.0.0
    print("\n=== 8. 最终端口检查 ===")
    out, _ = run_cmd(ssh, "ss -tlnp | grep 5000")
    print(out if out else "Port 5000 not listening")

    # 9. 查看api_server日志
    print("\n=== 9. API日志 ===")
    out, _ = run_cmd(ssh, "tail -20 /tmp/vlm_api.log")
    print(out)

    ssh.close()
    print("\nDone")

if __name__ == "__main__":
    main()
