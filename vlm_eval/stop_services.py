"""停止 VLM Eval 所有后台服务"""
import os
import signal
import subprocess

LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
PID_FILE = os.path.join(LOG_DIR, "services.pid")


def main():
    if not os.path.exists(PID_FILE):
        print("没有找到运行中的服务")
        return

    with open(PID_FILE, "r") as f:
        lines = f.readlines()

    for line in lines:
        name, pid = line.strip().split("=")
        try:
            subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True)
            print(f"已停止 {name} (PID={pid})")
        except Exception as e:
            print(f"停止 {name} 失败: {e}")

    os.remove(PID_FILE)
    print("所有服务已停止")


if __name__ == "__main__":
    main()
