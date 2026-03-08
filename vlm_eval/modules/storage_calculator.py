#!/usr/bin/env python3
"""存储空间计算与分批算法。"""
import os
import logging
from typing import List, Dict, Tuple, Any

logger = logging.getLogger("vlm_eval_pipeline")


def get_local_bag_size(bag_path: str) -> float:
    """递归统计本地 Bag 的磁盘大小 (GB)。
    
    Args:
        bag_path: 本地 Bag 路径 (如 /VLM/03_png/bag1)
    
    Returns:
        float: 大小 (GB)
    """
    if not os.path.exists(bag_path):
        return 0.0
    
    total_size = 0
    for dirpath, _, filenames in os.walk(bag_path):
        for filename in filenames:
            filepath = os.path.join(dirpath, filename)
            try:
                total_size += os.path.getsize(filepath)
            except (OSError, IOError):
                pass
    
    return total_size / (1024**3)  # 转换为 GB


def get_bags_sizes(bag_paths: List[str]) -> Dict[str, float]:
    """获取多个 Bag 的大小。
    
    Args:
        bag_paths: Bag 路径列表
    
    Returns:
        { "bag_path": size_gb, ... }
    """
    sizes = {}
    for path in bag_paths:
        sizes[path] = get_local_bag_size(path)
    return sizes


def calculate_batches_by_space(
    bags: List[str],
    available_gb: float,
    reserve_gb: float = 50.0
) -> List[List[str]]:
    """按空间自适应分批。
    
    贪心算法：按顺序将 Bag 放入当前批次，直到空间不足则新开一批。
    
    Args:
        bags: 所有 Bag 路径列表
        available_gb: 域控可用空间 (GB)
        reserve_gb: 预留空间 (GB)
    
    Returns:
        分批后的 Bag 列表: [[bag1, bag2], [bag3, bag4], ...]
    """
    usable_space = max(0, available_gb - reserve_gb)
    
    if usable_space <= 0:
        logger.warning("可用空间不足: available=%.2f, reserve=%.2f", available_gb, reserve_gb)
        # 如果空间不足，每个 bag 单独一批（需要清理才能继续）
        return [[bag] for bag in bags]
    
    # 计算每个 bag 的大小
    bag_sizes = get_bags_sizes(bags)
    
    batches = []
    current_batch = []
    current_batch_size = 0.0
    
    for bag in bags:
        bag_size = bag_sizes.get(bag, 0)
        
        # 如果单个 bag 就超过可用空间，单独成批
        if bag_size > usable_space:
            if current_batch:
                batches.append(current_batch)
            batches.append([bag])
            current_batch = []
            current_batch_size = 0.0
            continue
        
        # 检查能否放入当前批次
        if current_batch_size + bag_size <= usable_space:
            current_batch.append(bag)
            current_batch_size += bag_size
        else:
            # 当前批次满了，开新批次
            if current_batch:
                batches.append(current_batch)
            current_batch = [bag]
            current_batch_size = bag_size
    
    # 添加最后一批
    if current_batch:
        batches.append(current_batch)
    
    return batches


def calculate_batches_by_count(
    bags: List[str],
    per_batch: int = 10
) -> List[List[str]]:
    """按固定数量分批。
    
    Args:
        bags: 所有 Bag 路径列表
        per_batch: 每批 Bag 数量
    
    Returns:
        分批后的 Bag 列表
    """
    if per_batch <= 0:
        per_batch = 10
    
    return [bags[i:i + per_batch] for i in range(0, len(bags), per_batch)]


def generate_execution_plan(
    bags: List[str],
    prompts: List[Dict[str, str]],
    available_gb: float,
    batch_strategy: str = "by_space",
    bags_per_batch: int = 10,
    reserve_gb: float = 50.0
) -> Tuple[List[Dict], Dict[str, Any]]:
    """生成批量执行计划。
    
    执行顺序：先遍历所有提示词，每个提示词内部再遍历所有批次。
    即：prompt1-batch1, prompt1-batch2, ..., prompt2-batch1, prompt2-batch2, ...
    
    Args:
        bags: 所有 Bag 路径列表
        prompts: 提示词列表 [{"key": "xl_0225", "type": "xl", "text": "..."}, ...]
        available_gb: 域控可用空间
        batch_strategy: 分批策略 "by_space" 或 "by_count"
        bags_per_batch: 每批数量（by_count 模式）
        reserve_gb: 预留空间（by_space 模式）
    
    Returns:
        (execution_plan, stats)
        - execution_plan: 执行计划列表
        - stats: 统计信息
    """
    # 1. 分批
    if batch_strategy == "by_space":
        batches = calculate_batches_by_space(bags, available_gb, reserve_gb)
    else:
        batches = calculate_batches_by_count(bags, bags_per_batch)
    
    # 2. 生成执行计划
    execution_plan = []
    task_index = 0
    
    for prompt in prompts:
        for batch_idx, batch_bags in enumerate(batches):
            execution_plan.append({
                "task_index": task_index,
                "batch_index": batch_idx,
                "prompt_key": prompt["key"],
                "prompt_type": prompt.get("type", "xl"),
                "prompt_text": prompt.get("text", ""),
                "bags": batch_bags,
                "bags_count": len(batch_bags),
                "status": "pending",
                "task_id": None,
                "started_at": None,
                "finished_at": None,
            })
            task_index += 1
    
    # 3. 统计信息
    bag_sizes = get_bags_sizes(bags)
    total_size_gb = sum(bag_sizes.values())
    
    stats = {
        "total_bags": len(bags),
        "total_prompts": len(prompts),
        "total_tasks": len(execution_plan),
        "estimated_batches": len(batches),
        "bags_per_batch_avg": len(bags) / len(batches) if batches else 0,
        "total_size_gb": round(total_size_gb, 2),
        "batch_strategy": batch_strategy,
    }
    
    return execution_plan, stats


def estimate_space_needed(bags: List[str]) -> float:
    """估算所需空间。
    
    Args:
        bags: Bag 路径列表
    
    Returns:
        所需空间 (GB)
    """
    bag_sizes = get_bags_sizes(bags)
    return sum(bag_sizes.values())
