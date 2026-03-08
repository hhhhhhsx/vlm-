#!/usr/bin/env python3
"""批量任务队列管理。"""
import json
import os
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional

logger = logging.getLogger("vlm_eval_pipeline")

BATCH_QUEUES_DIR = "batch_queues"


class BatchQueue:
    """批量任务队列。"""
    
    def __init__(self, batch_id: str):
        self.batch_id = batch_id
        self.status = "created"  # created, running, paused, completed, failed, cancelled
        self.created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.updated_at = self.created_at
        self.config = {}
        self.execution_plan = []
        self.current_index = 0
        self.total_tasks = 0
        self.completed_tasks = 0
        self.failed_tasks = 0
        self.error = None
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典。"""
        return {
            "batch_id": self.batch_id,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "config": self.config,
            "execution_plan": self.execution_plan,
            "current_index": self.current_index,
            "total_tasks": self.total_tasks,
            "completed_tasks": self.completed_tasks,
            "failed_tasks": self.failed_tasks,
            "error": self.error,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BatchQueue":
        """从字典创建。"""
        queue = cls(data["batch_id"])
        queue.status = data.get("status", "created")
        queue.created_at = data.get("created_at", "")
        queue.updated_at = data.get("updated_at", "")
        queue.config = data.get("config", {})
        queue.execution_plan = data.get("execution_plan", [])
        queue.current_index = data.get("current_index", 0)
        queue.total_tasks = data.get("total_tasks", 0)
        queue.completed_tasks = data.get("completed_tasks", 0)
        queue.failed_tasks = data.get("failed_tasks", 0)
        queue.error = data.get("error")
        return queue
    
    def save(self):
        """持久化到文件。"""
        os.makedirs(BATCH_QUEUES_DIR, exist_ok=True)
        path = os.path.join(BATCH_QUEUES_DIR, f"{self.batch_id}.json")
        self.updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
        logger.info("批量队列已保存: %s", self.batch_id)
    
    @classmethod
    def load(cls, batch_id: str) -> Optional["BatchQueue"]:
        """从文件加载。"""
        path = os.path.join(BATCH_QUEUES_DIR, f"{batch_id}.json")
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls.from_dict(data)
    
    def get_current_task(self) -> Optional[Dict]:
        """获取当前待执行的任务。"""
        if self.current_index < len(self.execution_plan):
            return self.execution_plan[self.current_index]
        return None
    
    def mark_task_started(self, task_id: str):
        """标记当前任务已开始。"""
        if self.current_index < len(self.execution_plan):
            task = self.execution_plan[self.current_index]
            task["status"] = "running"
            task["task_id"] = task_id
            task["started_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.save()
    
    def mark_task_completed(self, success: bool = True, error: str = None):
        """标记当前任务已完成。"""
        if self.current_index < len(self.execution_plan):
            task = self.execution_plan[self.current_index]
            task["status"] = "completed" if success else "failed"
            task["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if error:
                task["error"] = error
            
            if success:
                self.completed_tasks += 1
            else:
                self.failed_tasks += 1
            
            self.current_index += 1
            self.save()
    
    def is_finished(self) -> bool:
        """检查是否全部完成。"""
        return self.current_index >= self.total_tasks
    
    def get_progress(self) -> Dict[str, Any]:
        """获取进度信息。"""
        return {
            "batch_id": self.batch_id,
            "status": self.status,
            "total_tasks": self.total_tasks,
            "current_index": self.current_index,
            "completed_tasks": self.completed_tasks,
            "failed_tasks": self.failed_tasks,
            "progress_percent": round(self.current_index / self.total_tasks * 100, 1) if self.total_tasks > 0 else 0,
            "current_task": self.get_current_task(),
        }


def generate_batch_id() -> str:
    """生成批量任务 ID。"""
    return f"batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def list_batch_queues() -> List[Dict[str, Any]]:
    """列出所有批量任务队列。"""
    if not os.path.exists(BATCH_QUEUES_DIR):
        return []
    
    queues = []
    for filename in os.listdir(BATCH_QUEUES_DIR):
        if filename.endswith(".json"):
            batch_id = filename[:-5]
            queue = BatchQueue.load(batch_id)
            if queue:
                queues.append({
                    "batch_id": queue.batch_id,
                    "status": queue.status,
                    "created_at": queue.created_at,
                    "total_tasks": queue.total_tasks,
                    "completed_tasks": queue.completed_tasks,
                    "failed_tasks": queue.failed_tasks,
                    "progress_percent": round(queue.current_index / queue.total_tasks * 100, 1) if queue.total_tasks > 0 else 0,
                })
    
    # 按创建时间倒序
    queues.sort(key=lambda x: x["created_at"], reverse=True)
    return queues


def delete_batch_queue(batch_id: str) -> bool:
    """删除批量任务队列。"""
    path = os.path.join(BATCH_QUEUES_DIR, f"{batch_id}.json")
    if os.path.exists(path):
        os.remove(path)
        logger.info("已删除批量队列: %s", batch_id)
        return True
    return False
