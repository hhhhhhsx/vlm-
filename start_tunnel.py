#!/usr/bin/env python3
"""启动 SSH 隧道，将本地 5000 端口转发到 Ubuntu 服务器的 5000 端口。

用法:
    python start_tunnel.py
    
然后在浏览器中访问: http://localhost:5000
"""
import paramiko
import socketserver
import select
import time
import os

HOST = os.environ.get("SSH_HOST", "10.182.99.70")
USER = os.environ.get("SSH_USER", "im")
PASS = os.environ.get("SSH_PASS", "").strip()
LOCAL_PORT = int(os.environ.get("LOCAL_PORT", "5000"))
REMOTE_PORT = 5000
CONNECT_TIMEOUT = 10
RECONNECT_DELAY = 5
KEEPALIVE_INTERVAL = 15
FORWARD_SELECT_TIMEOUT = 5
SERVER_POLL_INTERVAL = 1

class ForwardHandler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            channel = self.ssh_transport.open_channel(
                "direct-tcpip",
                (HOST, REMOTE_PORT),
                self.request.getpeername()
            )
        except Exception as e:
            print(f"转发失败: {e}")
            return
        
        if channel is None:
            print("无法打开通道")
            return
        
        print(f"隧道建立: {self.request.getpeername()} -> {HOST}:{REMOTE_PORT}")
        
        while True:
            try:
                r, _, _ = select.select([self.request, channel], [], [], FORWARD_SELECT_TIMEOUT)
            except Exception:
                break
            if not r:
                if not self.ssh_transport.is_active():
                    break
                continue
            if self.request in r:
                data = self.request.recv(1024)
                if len(data) == 0:
                    break
                channel.send(data)
            if channel in r:
                data = channel.recv(1024)
                if len(data) == 0:
                    break
                self.request.send(data)
        
        channel.close()
        self.request.close()

class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True

def run_tunnel_once():
    print(f"连接到 {HOST}...")
    
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    connect_kwargs = {
        "hostname": HOST,
        "username": USER,
        "timeout": CONNECT_TIMEOUT,
    }
    if PASS:
        connect_kwargs["password"] = PASS
    try:
        client.connect(**connect_kwargs)
    except Exception as e:
        print(f"SSH 连接失败: {e}")
        return False
    
    transport = client.get_transport()
    if transport is None or not transport.is_active():
        print("SSH transport 不可用")
        client.close()
        return False
    transport.set_keepalive(KEEPALIVE_INTERVAL)
    
    ForwardHandler.ssh_transport = transport
    
    try:
        server = ThreadedTCPServer(("127.0.0.1", LOCAL_PORT), ForwardHandler)
    except OSError as e:
        print(f"无法绑定本地端口 {LOCAL_PORT}: {e}")
        print("可能端口已被占用，请先关闭占用该端口的程序")
        client.close()
        return False
    server.timeout = SERVER_POLL_INTERVAL
    
    print(f"\n=== SSH 隧道已启动 ===")
    print(f"本地端口: http://localhost:{LOCAL_PORT}")
    print(f"转发到: {HOST}:{REMOTE_PORT}")
    print(f"\n现在可以在浏览器中访问前端页面了")
    print(f"按 Ctrl+C 停止隧道\n")
    
    try:
        while True:
            server.handle_request()
            if not transport.is_active():
                raise ConnectionError("SSH transport 已断开")
    except KeyboardInterrupt:
        print("\n隧道已关闭")
        return True
    except Exception as e:
        print(f"隧道连接异常: {e}")
    finally:
        server.server_close()
        client.close()
    return False


def main():
    while True:
        should_exit = run_tunnel_once()
        if should_exit:
            break
        print(f"{RECONNECT_DELAY} 秒后尝试重连...")
        time.sleep(RECONNECT_DELAY)

if __name__ == "__main__":
    main()
