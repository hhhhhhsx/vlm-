#!/usr/bin/env python3
"""域控空间管理 API - 查询空间、清理数据。"""
import logging
import os
import re
from typing import Dict, Any, List, Optional

logger = logging.getLogger("vlm_eval_pipeline")


def query_remote_space(ssh, remote_path: str) -> Dict[str, Any]:
    """查询域控指定路径的空间使用情况。
    
    Args:
        ssh: 已连接的 SSHExecutor
        remote_path: 远程路径 (如 /opt/update/vlm_bag)
    
    Returns:
        {
            "total_gb": float,
            "used_gb": float,
            "available_gb": float,
            "use_percent": float,
            "path": str,
            "existing_bags": [str],
            "existing_bags_size_gb": float
        }
    """
    result = {
        "total_gb": 0,
        "used_gb": 0,
        "available_gb": 0,
        "use_percent": 0,
        "path": remote_path,
        "existing_bags": [],
        "existing_bags_size_gb": 0,
    }
    
    # 1. 获取文件系统空间 (df -BG)
    exit_code, stdout, _ = ssh.execute(
        f'df -BG "{remote_path}" 2>/dev/null | tail -1',
        realtime_output=False
    )
    if exit_code == 0 and stdout.strip():
        # 解析: /dev/sda1  500G  350G  150G  70% /opt/update
        parts = stdout.strip().split()
        if len(parts) >= 4:
            try:
                result["total_gb"] = float(parts[1].replace("G", ""))
                result["used_gb"] = float(parts[2].replace("G", ""))
                result["available_gb"] = float(parts[3].replace("G", ""))
                if result["total_gb"] > 0:
                    result["use_percent"] = round(result["used_gb"] / result["total_gb"] * 100, 1)
            except (ValueError, IndexError):
                pass
    
    # 2. 列出已存在的 bag 目录
    exit_code, stdout, _ = ssh.execute(
        f'ls -d "{remote_path}"/*/ 2>/dev/null | xargs -n1 basename',
        realtime_output=False
    )
    if exit_code == 0 and stdout.strip():
        result["existing_bags"] = [b.strip() for b in stdout.strip().split("\n") if b.strip()]
    
    # 3. 计算已有 bag 的总大小
    if result["existing_bags"]:
        exit_code, stdout, _ = ssh.execute(
            f'du -sb "{remote_path}"/* 2>/dev/null | awk \'{{sum+=$1}} END {{print sum}}\'',
            realtime_output=False
        )
        if exit_code == 0 and stdout.strip():
            try:
                total_bytes = int(stdout.strip())
                result["existing_bags_size_gb"] = round(total_bytes / (1024**3), 2)
            except ValueError:
                pass
    
    return result


def get_remote_bag_sizes(ssh, remote_path: str, bag_names: List[str]) -> Dict[str, float]:
    """获取域控上指定 bag 的大小。
    
    Args:
        ssh: 已连接的 SSHExecutor
        remote_path: 远程数据根目录
        bag_names: bag 名称列表
    
    Returns:
        { "bag_name": size_gb, ... }
    """
    sizes = {}
    for bag in bag_names:
        bag_path = f"{remote_path}/{bag}"
        exit_code, stdout, _ = ssh.execute(
            f'du -sb "{bag_path}" 2>/dev/null | awk \'{{print $1}}\'',
            realtime_output=False
        )
        if exit_code == 0 and stdout.strip():
            try:
                sizes[bag] = int(stdout.strip()) / (1024**3)
            except ValueError:
                sizes[bag] = 0
        else:
            sizes[bag] = 0
    return sizes


def cleanup_remote_data(
    ssh,
    paths: List[str],
    dry_run: bool = False
) -> Dict[str, Any]:
    """删除域控指定数据。
    
    Args:
        ssh: 已连接的 SSHExecutor
        paths: 待删除的完整路径列表
        dry_run: 是否仅预览不实际删除
    
    Returns:
        {
            "success": bool,
            "deleted_count": int,
            "freed_space_gb": float,
            "details": [
                {"path": str, "size_gb": float, "deleted": bool, "error": str}
            ]
        }
    """
    result = {
        "success": True,
        "deleted_count": 0,
        "freed_space_gb": 0,
        "details": []
    }
    
    for path in paths:
        detail = {"path": path, "size_gb": 0, "deleted": False, "error": None}
        
        # 获取大小
        exit_code, stdout, _ = ssh.execute(
            f'du -sb "{path}" 2>/dev/null | awk \'{{print $1}}\'',
            realtime_output=False
        )
        if exit_code == 0 and stdout.strip():
            try:
                detail["size_gb"] = round(int(stdout.strip()) / (1024**3), 3)
            except ValueError:
                pass
        
        if not dry_run:
            # 执行删除
            exit_code, _, stderr = ssh.execute(
                f'rm -rf "{path}"',
                realtime_output=False
            )
            if exit_code == 0:
                detail["deleted"] = True
                result["deleted_count"] += 1
                result["freed_space_gb"] += detail["size_gb"]
                logger.info("已删除: %s (%.2f GB)", path, detail["size_gb"])
            else:
                detail["error"] = stderr.strip() if stderr else "删除失败"
                result["success"] = False
                logger.error("删除失败: %s - %s", path, detail["error"])
        else:
            detail["deleted"] = False
            result["freed_space_gb"] += detail["size_gb"]
        
        result["details"].append(detail)
    
    result["freed_space_gb"] = round(result["freed_space_gb"], 3)
    return result


def check_remote_path_exists(ssh, remote_path: str) -> bool:
    """检查域控路径是否存在。"""
    exit_code, stdout, _ = ssh.execute(
        f'test -e "{remote_path}" && echo "EXISTS" || echo "NOT_FOUND"',
        realtime_output=False
    )
    return "EXISTS" in stdout


def list_remote_bags(ssh, remote_path: str) -> Dict[str, Any]:
    """列出域控目录中所有 bag 的详细信息。
    
    Args:
        ssh: 已连接的 SSHExecutor
        remote_path: 远程数据根目录 (如 /opt/update/vlm_bag)
    
    Returns:
        {
            "path": str,
            "total_size_gb": float,
            "bags": [
                {"name": str, "size_gb": float, "size_mb": float, "file_count": int}
            ]
        }
    """
    result = {
        "path": remote_path,
        "total_size_gb": 0,
        "bags": []
    }
    
    # 获取每个子目录的名称、大小、文件数
    # 使用单条命令获取所有信息以提高效率
    exit_code, stdout, _ = ssh.execute(
        f'''cd "{remote_path}" 2>/dev/null && for d in */; do
            if [ -d "$d" ]; then
                name="${{d%/}}"
                size=$(du -sb "$d" 2>/dev/null | awk '{{print $1}}')
                count=$(find "$d" -type f 2>/dev/null | wc -l)
                echo "$name|$size|$count"
            fi
        done''',
        realtime_output=False
    )
    
    if exit_code == 0 and stdout.strip():
        total_bytes = 0
        for line in stdout.strip().split('\n'):
            if '|' in line:
                parts = line.split('|')
                if len(parts) >= 3:
                    try:
                        name = parts[0].strip()
                        size_bytes = int(parts[1].strip()) if parts[1].strip() else 0
                        file_count = int(parts[2].strip()) if parts[2].strip() else 0
                        
                        size_gb = round(size_bytes / (1024**3), 3)
                        size_mb = round(size_bytes / (1024**2), 1)
                        
                        result["bags"].append({
                            "name": name,
                            "size_gb": size_gb,
                            "size_mb": size_mb,
                            "file_count": file_count
                        })
                        total_bytes += size_bytes
                    except (ValueError, IndexError):
                        continue
        
        result["total_size_gb"] = round(total_bytes / (1024**3), 2)
    
    # 按大小降序排序
    result["bags"].sort(key=lambda x: x["size_gb"], reverse=True)
    
    return result
