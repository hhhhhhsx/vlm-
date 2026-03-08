"""
VLM Eval 自动启动服务
- 本地 API 服务 (localhost:5000)
- SSH 隧道 (localhost:5001 -> Ubuntu:5000)
- 前端 HTTP 服务器 (localhost:8080)

使用 .pyw 后缀，双击运行时不弹出黑色控制台窗口。
可通过系统托盘区域看到运行状态。
"""
import subprocess
import sys
import os
import time
import socket
import urllib.request
import urllib.error

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PYTHON = sys.executable
DASHBOARD_DIR = os.path.join(SCRIPT_DIR, "vlm_eval_dashboard")
LOG_DIR = os.path.join(SCRIPT_DIR, "logs")

os.makedirs(LOG_DIR, exist_ok=True)

tunnel_log = open(os.path.join(LOG_DIR, "tunnel.log"), "w", encoding="utf-8")
http_log = open(os.path.join(LOG_DIR, "http_server.log"), "w", encoding="utf-8")
api_log = open(os.path.join(LOG_DIR, "api_server.log"), "w", encoding="utf-8")

processes = []
API_PORT = 5000
TUNNEL_PORT = 5001
HTTP_PORT = 8080
CHECK_INTERVAL = 5
FAIL_THRESHOLD = 3
API_HEALTH_URL = f"http://127.0.0.1:{API_PORT}/api/v1/health"


def start_api_server():
    """启动本地 API 服务"""
    api_script = os.path.join(SCRIPT_DIR, "api_server.py")
    proc = subprocess.Popen(
        [PYTHON, api_script, "--host", "127.0.0.1", "--port", str(API_PORT)],
        stdout=api_log,
        stderr=api_log,
        cwd=SCRIPT_DIR,
    )
    processes.append(proc)
    return proc


def start_tunnel():
    """启动 SSH 隧道"""
    tunnel_script = os.path.join(SCRIPT_DIR, "start_tunnel.py")
    env = os.environ.copy()
    env["LOCAL_PORT"] = str(TUNNEL_PORT)
    proc = subprocess.Popen(
        [PYTHON, tunnel_script],
        stdout=tunnel_log,
        stderr=tunnel_log,
        cwd=SCRIPT_DIR,
        env=env,
    )
    processes.append(proc)
    return proc


def start_http_server():
    """启动前端 HTTP 服务器 (端口 8080)"""
    proc = subprocess.Popen(
        [PYTHON, "-m", "http.server", "8080"],
        stdout=http_log,
        stderr=http_log,
        cwd=DASHBOARD_DIR,
    )
    processes.append(proc)
    return proc


def log_message(log_file, message):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    log_file.write(f"[{timestamp}] {message}\n")
    log_file.flush()


def check_port_open(port, timeout=2):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def check_api_health(timeout=3):
    try:
        req = urllib.request.Request(API_HEALTH_URL, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def restart_process(proc, name, start_fn, log_file):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    log_message(log_file, f"{name} 开始重启")
    return start_fn()


def write_pid_file(api_proc, tunnel_proc, http_proc):
    pid_file = os.path.join(LOG_DIR, "services.pid")
    with open(pid_file, "w") as f:
        f.write(f"main={os.getpid()}\n")
        f.write(f"api={api_proc.pid}\n")
        f.write(f"tunnel={tunnel_proc.pid}\n")
        f.write(f"http={http_proc.pid}\n")


def main():
    api_proc = start_api_server()
    tunnel_proc = start_tunnel()
    http_proc = start_http_server()
    write_pid_file(api_proc, tunnel_proc, http_proc)
    api_fail_count = 0
    tunnel_fail_count = 0
    http_fail_count = 0

    # 保持主进程运行
    try:
        while True:
            if api_proc.poll() is not None:
                log_message(api_log, f"API Server 进程退出 (code={api_proc.returncode})，准备重启")
                time.sleep(2)
                api_proc = start_api_server()
                write_pid_file(api_proc, tunnel_proc, http_proc)
                api_fail_count = 0
            if tunnel_proc.poll() is not None:
                log_message(tunnel_log, f"SSH Tunnel 进程退出 (code={tunnel_proc.returncode})，准备重启")
                time.sleep(2)
                tunnel_proc = start_tunnel()
                write_pid_file(api_proc, tunnel_proc, http_proc)
                tunnel_fail_count = 0
            if http_proc.poll() is not None:
                log_message(http_log, f"HTTP Server 进程退出 (code={http_proc.returncode})，准备重启")
                time.sleep(2)
                http_proc = start_http_server()
                write_pid_file(api_proc, tunnel_proc, http_proc)
                http_fail_count = 0

            if check_api_health():
                api_fail_count = 0
            else:
                api_fail_count += 1
                log_message(api_log, f"API 健康检查失败，第 {api_fail_count} 次")
                if api_fail_count >= FAIL_THRESHOLD:
                    api_proc = restart_process(api_proc, "API Server", start_api_server, api_log)
                    write_pid_file(api_proc, tunnel_proc, http_proc)
                    api_fail_count = 0

            if check_port_open(TUNNEL_PORT):
                tunnel_fail_count = 0
            else:
                tunnel_fail_count += 1
                log_message(tunnel_log, f"SSH Tunnel 端口检查失败，第 {tunnel_fail_count} 次")
                if tunnel_fail_count >= FAIL_THRESHOLD:
                    tunnel_proc = restart_process(tunnel_proc, "SSH Tunnel", start_tunnel, tunnel_log)
                    write_pid_file(api_proc, tunnel_proc, http_proc)
                    tunnel_fail_count = 0

            if check_port_open(HTTP_PORT):
                http_fail_count = 0
            else:
                http_fail_count += 1
                log_message(http_log, f"HTTP 端口检查失败，第 {http_fail_count} 次")
                if http_fail_count >= FAIL_THRESHOLD:
                    http_proc = restart_process(http_proc, "HTTP Server", start_http_server, http_log)
                    write_pid_file(tunnel_proc, http_proc)
                    http_fail_count = 0

            time.sleep(CHECK_INTERVAL)
    except (KeyboardInterrupt, SystemExit):
        for p in list(processes):
            try:
                p.terminate()
            except Exception:
                pass


if __name__ == "__main__":
    main()
