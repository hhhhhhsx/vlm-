#!/usr/bin/env python3
"""检查Ubuntu API服务状态、部署最新文件并重启服务。"""
import paramiko
import os
import time

UBUNTU_HOST = "10.182.99.70"
UBUNTU_USER = "im"
UBUNTU_PASS = " "  # 空格密码
REMOTE_DIR = "/home/im/vlm_eval"

LOCAL_BASE = os.path.dirname(os.path.abspath(__file__))

# 需要部署的文件列表
FILES_TO_DEPLOY = [
    ("api_server.py", "api_server.py"),
    ("config/pipeline_config.yaml", "config/pipeline_config.yaml"),
    ("vlm_eval_dashboard/index.html", "vlm_eval_dashboard/index.html"),
    ("vlm_eval_dashboard/js/config.js", "vlm_eval_dashboard/js/config.js"),
    ("vlm_eval_dashboard/js/api.js", "vlm_eval_dashboard/js/api.js"),
    ("vlm_eval_dashboard/js/app.js", "vlm_eval_dashboard/js/app.js"),
    ("vlm_eval_dashboard/js/chart.js", "vlm_eval_dashboard/js/chart.js"),
    ("vlm_eval_dashboard/css/style.css", "vlm_eval_dashboard/css/style.css"),
]

def main():
    print(f"=== 连接到 {UBUNTU_HOST} ===")
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    try:
        ssh.connect(UBUNTU_HOST, username=UBUNTU_USER, password=UBUNTU_PASS, timeout=10)
        print("SSH 连接成功!")
    except Exception as e:
        print(f"SSH 连接失败: {e}")
        return
    
    # 1. 检查当前服务状态
    print("\n=== 检查 API 服务状态 ===")
    stdin, stdout, stderr = ssh.exec_command("ps aux | grep api_server | grep -v grep")
    processes = stdout.read().decode().strip()
    if processes:
        print(f"发现运行中的进程:\n{processes}")
    else:
        print("API 服务未运行")
    
    # 2. 检查端口
    stdin, stdout, stderr = ssh.exec_command("ss -tlnp | grep 5000")
    port_info = stdout.read().decode().strip()
    if port_info:
        print(f"端口5000状态: {port_info}")
    else:
        print("端口5000未被监听")
    
    # 3. 先杀掉旧进程
    print("\n=== 停止旧服务 ===")
    ssh.exec_command("pkill -f 'python.*api_server'")
    time.sleep(2)
    
    # 4. 创建必要目录
    print("\n=== 创建目录结构 ===")
    dirs_to_create = [
        f"{REMOTE_DIR}",
        f"{REMOTE_DIR}/config",
        f"{REMOTE_DIR}/vlm_eval_dashboard",
        f"{REMOTE_DIR}/vlm_eval_dashboard/js",
        f"{REMOTE_DIR}/vlm_eval_dashboard/css",
        f"{REMOTE_DIR}/results",
    ]
    for d in dirs_to_create:
        ssh.exec_command(f"mkdir -p {d}")
    time.sleep(1)
    
    # 5. 上传文件
    print("\n=== 上传文件 ===")
    sftp = ssh.open_sftp()
    for local_rel, remote_rel in FILES_TO_DEPLOY:
        local_path = os.path.join(LOCAL_BASE, local_rel)
        remote_path = f"{REMOTE_DIR}/{remote_rel}"
        if os.path.exists(local_path):
            try:
                sftp.put(local_path, remote_path)
                print(f"  OK: {local_rel} -> {remote_path}")
            except Exception as e:
                print(f"  FAIL: {local_rel} -> {e}")
        else:
            print(f"  SKIP: {local_rel} (文件不存在)")
    
    # 也上传 api_input.py 和 api_output.py 如果存在
    for extra_file in ["api_input.py", "api_output.py"]:
        local_path = os.path.join(LOCAL_BASE, extra_file)
        if os.path.exists(local_path):
            remote_path = f"{REMOTE_DIR}/{extra_file}"
            try:
                sftp.put(local_path, remote_path)
                print(f"  OK: {extra_file} -> {remote_path}")
            except Exception as e:
                print(f"  FAIL: {extra_file} -> {e}")
    
    sftp.close()
    
    # 6. 检查Python和pip
    print("\n=== 检查Python环境 ===")
    stdin, stdout, stderr = ssh.exec_command("which python3 && python3 --version")
    py_info = stdout.read().decode().strip()
    py_err = stderr.read().decode().strip()
    print(f"Python: {py_info} {py_err}")
    
    # 检查 flask 是否安装
    stdin, stdout, stderr = ssh.exec_command("python3 -c 'import flask; print(flask.__version__)' 2>&1")
    flask_ver = stdout.read().decode().strip()
    print(f"Flask: {flask_ver}")
    
    if "No module" in flask_ver or "Error" in flask_ver:
        print("Flask 未安装，尝试安装...")
        stdin, stdout, stderr = ssh.exec_command("pip3 install flask flask-cors pyyaml paramiko openpyxl 2>&1")
        install_output = stdout.read().decode().strip()
        print(f"安装输出: {install_output[-500:]}")
    
    # 也检查 flask-cors
    stdin, stdout, stderr = ssh.exec_command("python3 -c 'import flask_cors; print(\"flask-cors OK\")' 2>&1")
    cors_result = stdout.read().decode().strip()
    print(f"Flask-CORS: {cors_result}")
    
    if "No module" in cors_result or "Error" in cors_result:
        print("Flask-CORS 未安装，尝试安装...")
        stdin, stdout, stderr = ssh.exec_command("pip3 install flask-cors 2>&1")
        install_output = stdout.read().decode().strip()
        print(f"安装输出: {install_output[-500:]}")
    
    # 7. 启动服务
    print("\n=== 启动 API 服务 ===")
    start_cmd = f"cd {REMOTE_DIR} && nohup python3 api_server.py --host 0.0.0.0 --port 5000 > /tmp/vlm_api.log 2>&1 &"
    ssh.exec_command(start_cmd)
    time.sleep(3)
    
    # 8. 验证服务
    print("\n=== 验证服务状态 ===")
    stdin, stdout, stderr = ssh.exec_command("ps aux | grep api_server | grep -v grep")
    processes = stdout.read().decode().strip()
    if processes:
        print(f"服务已启动:\n{processes}")
    else:
        print("服务启动失败!")
        # 查看日志
        stdin, stdout, stderr = ssh.exec_command("cat /tmp/vlm_api.log")
        log = stdout.read().decode().strip()
        print(f"启动日志:\n{log}")
    
    # 9. 测试 health 接口
    print("\n=== 测试 health 接口 ===")
    stdin, stdout, stderr = ssh.exec_command("curl -s http://localhost:5000/api/v1/health 2>&1")
    health = stdout.read().decode().strip()
    print(f"Health: {health}")
    
    # 10. 测试 models 接口
    print("\n=== 测试 models 接口 ===")
    stdin, stdout, stderr = ssh.exec_command("curl -s http://localhost:5000/api/v1/config/models 2>&1")
    models = stdout.read().decode().strip()
    print(f"Models: {models}")
    
    # 11. 测试 prompts 接口
    print("\n=== 测试 prompts 接口 ===")
    stdin, stdout, stderr = ssh.exec_command("curl -s http://localhost:5000/api/v1/config/prompts 2>&1")
    prompts = stdout.read().decode().strip()
    print(f"Prompts: {prompts}")
    
    # 12. 检查防火墙
    print("\n=== 检查防火墙 ===")
    stdin, stdout, stderr = ssh.exec_command("sudo ufw status 2>/dev/null || iptables -L INPUT -n 2>/dev/null | head -20")
    fw = stdout.read().decode().strip()
    print(f"防火墙: {fw}")
    
    ssh.close()
    print("\n=== 完成 ===")
    print(f"前端页面请在浏览器中打开: file:///C:/Users/13454/Downloads/vlm_eval/vlm_eval/vlm_eval_dashboard/index.html")
    print(f"请使用 Ctrl+Shift+R 强制刷新浏览器以清除缓存")

if __name__ == "__main__":
    main()
