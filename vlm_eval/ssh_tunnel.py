#!/usr/bin/env python3
"""SSH隧道：将Ubuntu API端口转发到本地Windows。

运行后保持窗口打开，前端通过 http://localhost:5000 访问后端。
按 Ctrl+C 停止隧道。
"""
import paramiko
import select
import socketserver
import threading
import sys
import time

UBUNTU_HOST = "10.182.99.70"
UBUNTU_USER = "im"
UBUNTU_PASS = " "
REMOTE_PORT = 5000
LOCAL_PORT = 5000


class ForwardHandler(socketserver.BaseRequestHandler):
    """转发来自本地端口的连接到远程服务器。"""

    def handle(self):
        try:
            transport = self.server.ssh_transport
            chan = transport.open_channel(
                "direct-tcpip",
                ("127.0.0.1", REMOTE_PORT),
                self.request.getpeername(),
            )
        except Exception as e:
            print(f"[tunnel] 转发通道打开失败: {e}")
            return

        if chan is None:
            print("[tunnel] 转发通道打开失败 (channel is None)")
            return

        while True:
            r, _, _ = select.select([self.request, chan], [], [], 1)
            if self.request in r:
                data = self.request.recv(4096)
                if len(data) == 0:
                    break
                chan.send(data)
            if chan in r:
                data = chan.recv(4096)
                if len(data) == 0:
                    break
                self.request.send(data)

        chan.close()
        self.request.close()


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    print(f"正在连接到 {UBUNTU_HOST} ...")
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    try:
        ssh.connect(UBUNTU_HOST, username=UBUNTU_USER, password=UBUNTU_PASS, timeout=10)
    except Exception as e:
        print(f"SSH 连接失败: {e}")
        sys.exit(1)

    print("SSH 连接成功!")

    # 先确认远端服务正在运行
    stdin, stdout, stderr = ssh.exec_command(
        "curl -s http://127.0.0.1:5000/api/v1/health"
    )
    health = stdout.read().decode().strip()
    if '"ok"' not in health:
        print(f"远端 API 未响应: {health}")
        print("请先确保 api_server.py 在 Ubuntu 上运行")
        ssh.close()
        sys.exit(1)

    print(f"远端 API 正常: {health}")
    print(f"\n========================================")
    print(f"  SSH 隧道已建立!")
    print(f"  本地端口: http://localhost:{LOCAL_PORT}")
    print(f"  -> 转发到: {UBUNTU_HOST}:{REMOTE_PORT}")
    print(f"========================================")
    print(f"\n请在浏览器中打开前端页面，后端将通过本地隧道连接。")
    print(f"按 Ctrl+C 停止隧道...\n")

    transport = ssh.get_transport()

    server = ThreadedTCPServer(("127.0.0.1", LOCAL_PORT), ForwardHandler)
    server.ssh_transport = transport

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n隧道已关闭。")
    finally:
        server.shutdown()
        ssh.close()


if __name__ == "__main__":
    main()
