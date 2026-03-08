import unittest
from unittest.mock import patch

import api_batch
from api_server import create_app
from modules.batch_queue import delete_batch_queue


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


class Task3RegressionSpecTest(unittest.TestCase):
    def setUp(self):
        app = create_app("config/pipeline_config.yaml")
        app.testing = True
        self.client = app.test_client()
        self.created_batches = []

    def tearDown(self):
        for batch_id in self.created_batches:
            delete_batch_queue(batch_id)
            api_batch._executor_stop_flags.pop(batch_id, None)
            api_batch._executor_threads.pop(batch_id, None)

    def _build_batch(self, bag_name="bag_ok"):
        result = api_batch.create_batch_queue(
            llm_engine="llm_test",
            vit_engine="vit_test",
            bags=[f"/tmp/{bag_name}"],
            prompts=[{"key": "p1", "type": "xl", "text": "demo"}],
            ssh_config=None,
            pipeline_config={"remote": {"data_root": "/opt/update/vlm_bag"}},
            auto_cleanup=False,
        )
        batch_id = result["batch_id"]
        self.created_batches.append(batch_id)
        return batch_id

    def test_frontend_and_backend_storage_endpoint_contract(self):
        with open("vlm_eval_dashboard/js/api.js", "r", encoding="utf-8") as f:
            api_js = f.read()
        with open("vlm_eval_dashboard/js/batch_scheduler.js", "r", encoding="utf-8") as f:
            scheduler_js = f.read()
        with open("api_server.py", "r", encoding="utf-8") as f:
            api_server_py = f.read()

        self.assertIn("async listStorageBags()", api_js)
        self.assertIn("return this.request('/api/v1/storage/bags')", api_js)
        self.assertIn("@app.route(\"/api/v1/storage/bags\", methods=[\"GET\"])", api_server_py)
        self.assertIn("if (status === 'error')", scheduler_js)
        self.assertIn("if (status === 'empty' || bagCount === 0)", scheduler_js)
        self.assertIn("result.message || '目录为空'", scheduler_js)

    def test_storage_bags_success_empty_error(self):
        with patch("modules.ssh_executor.SSHExecutor", _FakeSSH), patch(
            "api_storage.list_remote_bags",
            return_value={
                "path": "/opt/update/vlm_bag",
                "bags": [{"name": "bag_a", "size_mb": 12, "file_count": 3}],
                "total_size_gb": 0.01,
            },
        ):
            resp = self.client.get("/api/v1/storage/bags")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertEqual(data["status"], "success")
            self.assertEqual(data["bag_count"], 1)
            self.assertEqual(data["request_meta"]["endpoint"], "/api/v1/storage/bags")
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

        with patch("modules.ssh_executor.SSHExecutor", _FailSSH):
            resp = self.client.get("/api/v1/storage/bags")
            self.assertEqual(resp.status_code, 500)
            data = resp.get_json()
            self.assertEqual(data["status"], "error")
            self.assertEqual(data["bag_count"], 0)
            self.assertIn("获取域控 Bag 列表失败", data["message"])

    def test_batch_runs_to_completion_with_valid_bag(self):
        batch_id = self._build_batch("bag_valid")
        with patch(
            "api_batch.create_eval_task",
            return_value={
                "task_id": "task_valid",
                "triggered": True,
                "deploy": {"bags": {"uploaded": 1, "existing": 0}},
            },
        ), patch("api_batch._find_missing_remote_bags", return_value=[]), patch(
            "api_batch._wait_for_task_queryable",
            return_value="running",
        ), patch(
            "api_batch._wait_for_task_completion",
            return_value="completed",
        ), patch(
            "api_batch.time.sleep",
            return_value=None,
        ):
            api_batch._execute_batch_queue(
                batch_id=batch_id,
                ssh_config={"host": "x", "username": "x", "password": "x"},
                pipeline_config={"remote": {"data_root": "/opt/update/vlm_bag"}},
            )

        status = api_batch.get_batch_status(batch_id)
        task = status["execution_plan"][0]
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["completed_tasks"], 1)
        self.assertEqual(status["failed_tasks"], 0)
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["stage"], "process")

    def test_batch_fails_fast_with_missing_bag(self):
        batch_id = self._build_batch("bag_missing")
        with patch(
            "api_batch.create_eval_task",
            return_value={
                "task_id": "task_missing",
                "triggered": True,
                "deploy": {"bags": {"uploaded": 0, "existing": 1}},
            },
        ), patch("api_batch._find_missing_remote_bags", return_value=["bag_missing"]), patch(
            "api_batch.time.sleep",
            return_value=None,
        ):
            api_batch._execute_batch_queue(
                batch_id=batch_id,
                ssh_config={"host": "x", "username": "x", "password": "x"},
                pipeline_config={"remote": {"data_root": "/opt/update/vlm_bag"}},
            )

        status = api_batch.get_batch_status(batch_id)
        task = status["execution_plan"][0]
        self.assertEqual(status["status"], "failed")
        self.assertEqual(status["failed_tasks"], 1)
        self.assertEqual(task["status"], "failed")
        self.assertEqual(task["stage"], "transfer")
        self.assertIn("域控缺失", task["error"])

    def test_batch_converges_when_not_found_after_trigger(self):
        batch_id = self._build_batch("bag_query")
        with patch(
            "api_batch.create_eval_task",
            return_value={
                "task_id": "task_query",
                "triggered": True,
                "deploy": {"bags": {"uploaded": 1, "existing": 0}},
            },
        ), patch("api_batch._find_missing_remote_bags", return_value=[]), patch(
            "api_batch._wait_for_task_queryable",
            return_value="not_found",
        ), patch(
            "api_batch.time.sleep",
            return_value=None,
        ):
            api_batch._execute_batch_queue(
                batch_id=batch_id,
                ssh_config={"host": "x", "username": "x", "password": "x"},
                pipeline_config={"remote": {"data_root": "/opt/update/vlm_bag"}},
            )

        status = api_batch.get_batch_status(batch_id)
        task = status["execution_plan"][0]
        self.assertEqual(status["status"], "failed")
        self.assertEqual(task["status"], "failed")
        self.assertIn("连续未找到", task["error"])

    def test_batch_status_contract_matches_frontend_fields(self):
        batch_id = self._build_batch("bag_contract")
        with patch(
            "api_batch.create_eval_task",
            return_value={
                "task_id": "task_contract",
                "triggered": True,
                "deploy": {"bags": {"uploaded": 1, "existing": 0}},
            },
        ), patch("api_batch._find_missing_remote_bags", return_value=[]), patch(
            "api_batch._wait_for_task_queryable",
            return_value="running",
        ), patch(
            "api_batch._wait_for_task_completion",
            return_value="completed",
        ), patch(
            "api_batch.time.sleep",
            return_value=None,
        ):
            api_batch._execute_batch_queue(
                batch_id=batch_id,
                ssh_config={"host": "x", "username": "x", "password": "x"},
                pipeline_config={"remote": {"data_root": "/opt/update/vlm_bag"}},
            )

        resp = self.client.get(f"/api/v1/batch/{batch_id}/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("status", data)
        self.assertIn("execution_plan", data)
        self.assertTrue(len(data["execution_plan"]) > 0)
        task = data["execution_plan"][0]
        self.assertIn("status", task)
        self.assertIn("stage", task)
        self.assertIn("error", task)

        with open("vlm_eval_dashboard/js/batch_scheduler.js", "r", encoding="utf-8") as f:
            scheduler_js = f.read()
        self.assertIn("task.status === 'running'", scheduler_js)
        self.assertIn("const stage = task.stage || 'transfer';", scheduler_js)


if __name__ == "__main__":
    unittest.main()
