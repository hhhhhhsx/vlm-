import unittest
from unittest.mock import patch

import api_batch
from api_server import create_app


class _FakeSSH:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def connect(self):
        return None

    def close(self):
        return None


class _FailSSH:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def connect(self):
        raise RuntimeError("ssh unavailable")

    def close(self):
        return None


class Task12SpecTest(unittest.TestCase):
    def setUp(self):
        app = create_app("config/pipeline_config.yaml")
        app.testing = True
        self.client = app.test_client()

    def test_storage_bags_success_and_empty_status(self):
        with patch("modules.ssh_executor.SSHExecutor", _FakeSSH), patch(
            "api_storage.list_remote_bags",
            return_value={"path": "/opt/update/vlm_bag", "bags": [{"name": "a"}], "total_size_gb": 1.2},
        ):
            resp = self.client.get("/api/v1/storage/bags")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertEqual(data["status"], "success")
            self.assertEqual(data["bag_count"], 1)
            self.assertEqual(data["request_meta"]["method"], "GET")

        with patch("modules.ssh_executor.SSHExecutor", _FakeSSH), patch(
            "api_storage.list_remote_bags",
            return_value={"path": "/opt/update/vlm_bag", "bags": [], "total_size_gb": 0},
        ):
            resp = self.client.get("/api/v1/storage/bags")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertEqual(data["status"], "empty")
            self.assertEqual(data["bag_count"], 0)

    def test_storage_bags_error_status(self):
        with patch("modules.ssh_executor.SSHExecutor", _FailSSH):
            resp = self.client.get("/api/v1/storage/bags")
            self.assertEqual(resp.status_code, 500)
            data = resp.get_json()
            self.assertEqual(data["status"], "error")
            self.assertEqual(data["bag_count"], 0)
            self.assertTrue(data["error"])

    def test_transfer_gate_requires_bag_and_trigger(self):
        result = api_batch._validate_transfer_gate(
            result={
                "task_id": "task_x",
                "triggered": True,
                "deploy": {"bags": {"uploaded": 0, "existing": 0}},
            },
            local_bag_paths=["/tmp/bag1"],
            ssh_config={"host": "x", "username": "x", "password": "x"},
            remote_data_root="/opt/update/vlm_bag",
        )
        self.assertFalse(result["ok"])
        self.assertIn("传输校验失败", result["error"])

        with patch("api_batch._find_missing_remote_bags", return_value=["bag1"]):
            result = api_batch._validate_transfer_gate(
                result={
                    "task_id": "task_x",
                    "triggered": True,
                    "deploy": {"bags": {"uploaded": 0, "existing": 1}},
                },
                local_bag_paths=["/tmp/bag1"],
                ssh_config={"host": "x", "username": "x", "password": "x"},
                remote_data_root="/opt/update/vlm_bag",
            )
            self.assertFalse(result["ok"])
            self.assertIn("缺失", result["error"])

    def test_wait_for_task_queryable_converges_not_found(self):
        with patch("api_batch.get_task_status", return_value="not_found"), patch("time.sleep", return_value=None):
            status = api_batch._wait_for_task_queryable("task_x", "batch_x", timeout=3, poll_interval=0)
            self.assertEqual(status, "not_found")


if __name__ == "__main__":
    unittest.main()
