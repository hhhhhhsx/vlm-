import logging
import os
import sys
import time

import paramiko

logger = logging.getLogger("vlm_eval_pipeline")


class SSHExecutor:
    """封装 paramiko SSH 连接、SFTP 文件传输和远程命令执行。"""

    def __init__(self, host, port, username, password, timeout=30):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.timeout = timeout
        self._client = None
        self._sftp = None

    def connect(self, max_retries=3, retry_delay=5):
        """建立 SSH 连接，失败自动重试。"""
        for attempt in range(1, max_retries + 1):
            try:
                client = paramiko.SSHClient()
                client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                client.connect(
                    hostname=self.host,
                    port=self.port,
                    username=self.username,
                    password=self.password,
                    timeout=self.timeout,
                )
                self._client = client
                self._sftp = client.open_sftp()
                logger.info("SSH 连接成功: %s@%s:%s", self.username, self.host, self.port)
                return
            except Exception as e:
                logger.warning("SSH 连接失败 (尝试 %d/%d): %s", attempt, max_retries, e)
                if attempt < max_retries:
                    time.sleep(retry_delay)
                else:
                    raise RuntimeError(
                        f"SSH 连接失败，已重试 {max_retries} 次: {e}"
                    ) from e

    def upload_file(self, local_path, remote_path):
        """上传本地文件到远程路径。"""
        if self._sftp is None:
            raise RuntimeError("SSH 未连接，请先调用 connect()")
        remote_dir = os.path.dirname(remote_path)
        if remote_dir:
            self._ensure_remote_dir(remote_dir)
        self._sftp.put(local_path, remote_path)
        local_size = os.path.getsize(local_path)
        remote_size = self._sftp.stat(remote_path).st_size
        if local_size != remote_size:
            raise IOError(
                f"文件上传校验失败: 本地 {local_size} 字节, 远程 {remote_size} 字节"
            )
        logger.info("上传完成: %s -> %s (%d 字节)", local_path, remote_path, local_size)

    def download_file(self, remote_path, local_path):
        """从远程下载文件到本地。"""
        if self._sftp is None:
            raise RuntimeError("SSH 未连接，请先调用 connect()")
        local_dir = os.path.dirname(local_path)
        if local_dir:
            os.makedirs(local_dir, exist_ok=True)
        self._sftp.get(remote_path, local_path)
        remote_size = self._sftp.stat(remote_path).st_size
        local_size = os.path.getsize(local_path)
        if remote_size != local_size:
            raise IOError(
                f"文件下载校验失败: 远程 {remote_size} 字节, 本地 {local_size} 字节"
            )
        logger.info("下载完成: %s -> %s (%d 字节)", remote_path, local_path, local_size)

    def execute(self, command, realtime_output=True, timeout=3600):
        """执行远程命令。

        Args:
            command: 要执行的 shell 命令
            realtime_output: 是否实时打印 stdout
            timeout: 命令超时时间（秒）

        Returns:
            tuple: (exit_code, stdout_text, stderr_text)
        """
        if self._client is None:
            raise RuntimeError("SSH 未连接，请先调用 connect()")

        logger.info("远程执行: %s", command)
        transport = self._client.get_transport()
        channel = transport.open_session()
        channel.settimeout(timeout)
        channel.exec_command(command)

        stdout_chunks = []
        stderr_chunks = []

        while True:
            if channel.recv_ready():
                data = channel.recv(4096)
                if data:
                    text = data.decode("utf-8", errors="replace")
                    stdout_chunks.append(text)
                    if realtime_output:
                        sys.stdout.write(text)
                        sys.stdout.flush()
            if channel.recv_stderr_ready():
                data = channel.recv_stderr(4096)
                if data:
                    text = data.decode("utf-8", errors="replace")
                    stderr_chunks.append(text)
            if channel.exit_status_ready():
                # 读取剩余数据
                while channel.recv_ready():
                    data = channel.recv(4096)
                    if data:
                        text = data.decode("utf-8", errors="replace")
                        stdout_chunks.append(text)
                        if realtime_output:
                            sys.stdout.write(text)
                            sys.stdout.flush()
                while channel.recv_stderr_ready():
                    data = channel.recv_stderr(4096)
                    if data:
                        stderr_chunks.append(data.decode("utf-8", errors="replace"))
                break
            time.sleep(0.1)

        exit_code = channel.recv_exit_status()
        stdout_text = "".join(stdout_chunks)
        stderr_text = "".join(stderr_chunks)

        if exit_code != 0:
            logger.error("远程命令失败 (返回码 %d): %s", exit_code, command)
            if stderr_text.strip():
                logger.error("stderr: %s", stderr_text.strip()[:500])
        else:
            logger.info("远程命令执行成功 (返回码 0)")

        return exit_code, stdout_text, stderr_text

    def upload_directory(self, local_dir, remote_dir, progress_callback=None):
        """递归上传本地目录到远程路径。

        Args:
            local_dir: 本地目录路径
            remote_dir: 远程目标目录路径
            progress_callback: 进度回调函数 callback(uploaded_files, total_files, uploaded_bytes, total_bytes, current_file)
        """
        if self._sftp is None:
            raise RuntimeError("SSH 未连接，请先调用 connect()")
        if not os.path.isdir(local_dir):
            raise FileNotFoundError(f"本地目录不存在: {local_dir}")

        self._ensure_remote_dir(remote_dir)
        
        # 先统计总文件数和总大小
        all_files = []
        total_bytes_to_upload = 0
        for root, dirs, files in os.walk(local_dir):
            rel = os.path.relpath(root, local_dir)
            if rel == ".":
                remote_sub = remote_dir
            else:
                remote_sub = remote_dir + "/" + rel.replace(os.sep, "/")
            for fname in files:
                local_file = os.path.join(root, fname)
                remote_file = remote_sub + "/" + fname
                fsize = os.path.getsize(local_file)
                all_files.append((local_file, remote_file, remote_sub, fsize))
                total_bytes_to_upload += fsize
        
        total_files = len(all_files)
        file_count = 0
        total_bytes = 0
        created_dirs = set()

        for local_file, remote_file, remote_sub, fsize in all_files:
            # 确保远程目录存在
            if remote_sub not in created_dirs:
                self._ensure_remote_dir(remote_sub)
                created_dirs.add(remote_sub)
            
            # 上传文件
            self._sftp.put(local_file, remote_file)
            file_count += 1
            total_bytes += fsize
            
            # 回调进度
            if progress_callback:
                progress_callback(file_count, total_files, total_bytes, total_bytes_to_upload, os.path.basename(local_file))
            elif file_count % 50 == 0:
                logger.info("  已上传 %d 个文件 (%.1f MB)...",
                            file_count, total_bytes / 1048576)

        logger.info("目录上传完成: %s -> %s (%d 个文件, %.1f MB)",
                    local_dir, remote_dir, file_count, total_bytes / 1048576)
        return file_count, total_bytes

    def upload_directory_iter(self, local_dir, remote_dir):
        """递归上传本地目录到远程路径（生成器版本，实时返回进度）。

        Args:
            local_dir: 本地目录路径
            remote_dir: 远程目标目录路径
            
        Yields:
            dict: 进度信息 {uploaded_files, total_files, uploaded_bytes, total_bytes, current_file, percent}
        """
        if self._sftp is None:
            raise RuntimeError("SSH 未连接，请先调用 connect()")
        if not os.path.isdir(local_dir):
            raise FileNotFoundError(f"本地目录不存在: {local_dir}")

        self._ensure_remote_dir(remote_dir)
        
        # 先统计总文件数和总大小
        all_files = []
        total_bytes_to_upload = 0
        for root, dirs, files in os.walk(local_dir):
            rel = os.path.relpath(root, local_dir)
            if rel == ".":
                remote_sub = remote_dir
            else:
                remote_sub = remote_dir + "/" + rel.replace(os.sep, "/")
            for fname in files:
                local_file = os.path.join(root, fname)
                remote_file = remote_sub + "/" + fname
                fsize = os.path.getsize(local_file)
                all_files.append((local_file, remote_file, remote_sub, fsize))
                total_bytes_to_upload += fsize
        
        total_files = len(all_files)
        file_count = 0
        total_bytes = 0
        created_dirs = set()
        last_yield_percent = -1

        for local_file, remote_file, remote_sub, fsize in all_files:
            # 确保远程目录存在
            if remote_sub not in created_dirs:
                self._ensure_remote_dir(remote_sub)
                created_dirs.add(remote_sub)
            
            # 上传文件
            self._sftp.put(local_file, remote_file)
            file_count += 1
            total_bytes += fsize
            
            # 计算进度百分比
            percent = int(total_bytes * 100 / total_bytes_to_upload) if total_bytes_to_upload > 0 else 100
            
            # 每 5% 或每 20 个文件 yield 一次，避免过于频繁
            if percent >= last_yield_percent + 5 or file_count % 20 == 0 or file_count == total_files:
                last_yield_percent = percent
                yield {
                    "uploaded_files": file_count,
                    "total_files": total_files,
                    "uploaded_bytes": total_bytes,
                    "total_bytes": total_bytes_to_upload,
                    "current_file": os.path.basename(local_file),
                    "percent": percent,
                }

        logger.info("目录上传完成: %s -> %s (%d 个文件, %.1f MB)",
                    local_dir, remote_dir, file_count, total_bytes / 1048576)

    def close(self):
        """关闭 SSH 和 SFTP 连接。"""
        if self._sftp is not None:
            try:
                self._sftp.close()
            except Exception:
                pass
            self._sftp = None
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
            logger.info("SSH 连接已关闭")

    def _ensure_remote_dir(self, remote_dir):
        """确保远程目录存在。"""
        try:
            self._sftp.stat(remote_dir)
        except FileNotFoundError:
            self._ensure_remote_dir(os.path.dirname(remote_dir))
            self._sftp.mkdir(remote_dir)

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False
