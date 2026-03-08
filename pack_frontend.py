"""
打包前端部署文件
将前端页面、SSH隧道、自动启动服务等文件打包为 zip，
可在其他 Windows 机器上解压后一键部署使用。
"""
import zipfile
import os
import sys
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_NAME = f"vlm_eval_frontend_deploy_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
OUTPUT_PATH = os.path.join(SCRIPT_DIR, OUTPUT_NAME)

# 需要打包的文件/目录
PACK_ITEMS = [
    # 前端页面
    "vlm_eval_dashboard",
    # 服务脚本
    "start_tunnel.py",
    "start_services.pyw",
    "stop_services.py",
    # 部署辅助
    "setup_frontend.bat",
]


def add_dir_to_zip(zf, dir_path, arc_prefix):
    """递归添加目录到 zip"""
    for root, dirs, files in os.walk(dir_path):
        # 跳过 __pycache__
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files:
            full = os.path.join(root, f)
            arc = os.path.join(arc_prefix, os.path.relpath(full, dir_path))
            zf.write(full, arc)


def main():
    print(f"正在打包前端部署文件...")

    with zipfile.ZipFile(OUTPUT_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in PACK_ITEMS:
            full_path = os.path.join(SCRIPT_DIR, item)
            if not os.path.exists(full_path):
                print(f"  [跳过] {item} (不存在)")
                continue

            if os.path.isdir(full_path):
                add_dir_to_zip(zf, full_path, item)
                count = sum(len(fs) for _, _, fs in os.walk(full_path))
                print(f"  [目录] {item}/ ({count} 个文件)")
            else:
                zf.write(full_path, item)
                print(f"  [文件] {item}")

    size_kb = os.path.getsize(OUTPUT_PATH) / 1024
    print(f"\n打包完成: {OUTPUT_PATH}")
    print(f"文件大小: {size_kb:.1f} KB")
    print(f"\n使用方法:")
    print(f"  1. 将 {OUTPUT_NAME} 复制到目标 Windows 机器")
    print(f"  2. 解压到任意目录")
    print(f"  3. 双击 setup_frontend.bat 完成自动部署")


if __name__ == "__main__":
    main()
