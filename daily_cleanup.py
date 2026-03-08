#!/usr/bin/env python3
"""每日清理脚本 - 清理前一天早上9点之前的任务记录。

用于 cron 定时任务，每天早上 9:00 执行。
保留规则：保留从前一天9:00到今天9:00之间创建的记录。
"""
import os
import sys
import json
import shutil
import logging
from datetime import datetime, timedelta

# 配置
RESULTS_DIR = "/home/im/vlm_eval/results"
BATCH_QUEUES_DIR = "/home/im/vlm_eval/batch_queues"
CONFIGS_DIR = "/home/im/vlm_eval/configs"
LOG_FILE = "/home/im/vlm_eval/logs/daily_cleanup.log"

# 设置日志
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def get_cutoff_time():
    """获取截止时间（前一天早上9点）。"""
    now = datetime.now()
    today_9am = now.replace(hour=9, minute=0, second=0, microsecond=0)
    
    if now < today_9am:
        # 当前时间在今天9点之前，截止时间是前天9点
        cutoff = today_9am - timedelta(days=2)
    else:
        # 当前时间在今天9点之后，截止时间是昨天9点
        cutoff = today_9am - timedelta(days=1)
    
    return cutoff


def cleanup_results(cutoff: datetime) -> int:
    """清理旧的结果目录。"""
    if not os.path.exists(RESULTS_DIR):
        return 0
    
    deleted = 0
    for name in os.listdir(RESULTS_DIR):
        path = os.path.join(RESULTS_DIR, name)
        if not os.path.isdir(path):
            continue
        
        # 检查 state.json 获取创建时间
        state_file = os.path.join(path, "state.json")
        if os.path.exists(state_file):
            try:
                with open(state_file, "r", encoding="utf-8") as f:
                    state = json.load(f)
                created_at = state.get("created_at", "")
                if created_at:
                    created_time = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
                    if created_time < cutoff:
                        shutil.rmtree(path)
                        logger.info(f"删除结果目录: {name} (创建于 {created_at})")
                        deleted += 1
                        continue
            except Exception as e:
                logger.warning(f"读取 state.json 失败: {name} - {e}")
        
        # 如果没有 state.json，根据目录修改时间判断
        mtime = datetime.fromtimestamp(os.path.getmtime(path))
        if mtime < cutoff:
            shutil.rmtree(path)
            logger.info(f"删除结果目录: {name} (修改于 {mtime})")
            deleted += 1
    
    return deleted


def cleanup_batch_queues(cutoff: datetime) -> int:
    """清理旧的批量任务队列。"""
    if not os.path.exists(BATCH_QUEUES_DIR):
        return 0
    
    deleted = 0
    for name in os.listdir(BATCH_QUEUES_DIR):
        if not name.endswith(".json"):
            continue
        
        path = os.path.join(BATCH_QUEUES_DIR, name)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            created_at = data.get("created_at", "")
            if created_at:
                created_time = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
                if created_time < cutoff:
                    os.remove(path)
                    logger.info(f"删除批量队列: {name} (创建于 {created_at})")
                    deleted += 1
        except Exception as e:
            logger.warning(f"处理批量队列失败: {name} - {e}")
    
    return deleted


def cleanup_configs(cutoff: datetime) -> int:
    """清理旧的配置文件。"""
    if not os.path.exists(CONFIGS_DIR):
        return 0
    
    deleted = 0
    for name in os.listdir(CONFIGS_DIR):
        if not name.endswith(".json"):
            continue
        
        path = os.path.join(CONFIGS_DIR, name)
        mtime = datetime.fromtimestamp(os.path.getmtime(path))
        if mtime < cutoff:
            os.remove(path)
            logger.info(f"删除配置文件: {name} (修改于 {mtime})")
            deleted += 1
    
    return deleted


def main():
    """主函数。"""
    logger.info("=" * 50)
    logger.info("开始每日清理任务")
    
    cutoff = get_cutoff_time()
    logger.info(f"截止时间: {cutoff.strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"将删除此时间之前创建的记录")
    
    # 清理各类数据
    results_deleted = cleanup_results(cutoff)
    queues_deleted = cleanup_batch_queues(cutoff)
    configs_deleted = cleanup_configs(cutoff)
    
    logger.info(f"清理完成: 结果目录 {results_deleted} 个, 批量队列 {queues_deleted} 个, 配置文件 {configs_deleted} 个")
    logger.info("=" * 50)


if __name__ == "__main__":
    main()
