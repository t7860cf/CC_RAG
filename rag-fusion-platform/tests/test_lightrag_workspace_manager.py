import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.config import Settings
from rag_fusion_api.workspace_manager import LightRagWorkspaceManager


class FakeHealthResponse:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class LightRagWorkspaceManagerTest(unittest.TestCase):
    def test_api_reuses_workspace_manager_for_same_settings(self):
        from rag_fusion_api.main import get_workspace_manager

        settings = Settings()

        self.assertIs(get_workspace_manager(settings), get_workspace_manager(settings))
    @patch("rag_fusion_api.workspace_manager.Popen")
    def test_legacy_backend_reuses_existing_server(self, popen):
        manager = LightRagWorkspaceManager(Settings())

        manager.ensure_running(
            {
                "workspace": "",
                "base_url": "http://127.0.0.1:9621",
                "port": None,
                "is_legacy": True,
            }
        )

        popen.assert_not_called()

    def test_dedicated_backend_starts_isolated_server(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            executable = root / "lightrag-server.exe"
            executable.touch()
            settings = Settings(
                lightrag_server_executable=str(executable),
                lightrag_server_root=str(root),
                lightrag_workspace_runtime_root=str(root / "runtime"),
                tiktoken_cache_dir=str(root / "tokens"),
                model_usage_log_path=str(root / "model_usage.jsonl"),
                lightrag_startup_timeout_seconds=1.0,
            )
            manager = LightRagWorkspaceManager(settings)
            backend = {
                "workspace": "kb_abc123",
                "base_url": "http://127.0.0.1:9630",
                "port": 9630,
                "is_legacy": False,
            }

            with (
                patch(
                    "rag_fusion_api.workspace_manager.urlopen",
                    side_effect=[URLError("offline"), URLError("offline"), FakeHealthResponse()],
                ),
                patch("rag_fusion_api.workspace_manager.Popen") as popen,
                patch("rag_fusion_api.workspace_manager.sleep"),
            ):
                process = popen.return_value
                process.poll.return_value = None
                manager.ensure_running(backend)
                manager.close()

            command = popen.call_args.args[0]
            options = popen.call_args.kwargs
            runtime = root / "runtime" / "kb_abc123"

            self.assertIn("--workspace", command)
            self.assertIn("kb_abc123", command)
            self.assertIn("9630", command)
            self.assertEqual(options["cwd"], str(root))
            self.assertEqual(options["env"]["WORKING_DIR"], str(runtime / "storage"))
            self.assertEqual(options["env"]["INPUT_DIR"], str(runtime / "inputs"))
            self.assertEqual(options["env"]["ENABLE_LLM_CACHE"], "false")
            self.assertEqual(options["env"]["ENABLE_LLM_CACHE_FOR_EXTRACT"], "true")
            self.assertEqual(options["env"]["RAG_FUSION_MODEL_USAGE_LOG"], str(root / "model_usage.jsonl"))
            self.assertEqual(options["env"]["RAG_FUSION_WORKSPACE"], "kb_abc123")
            self.assertEqual(options["env"]["MINERU_IR_GRANULARITY"], "paragraph")
            self.assertTrue((runtime / "logs").is_dir())

    def test_dedicated_backend_passes_native_rerank_env(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            executable = root / "lightrag-server.exe"
            executable.touch()
            settings = Settings(
                lightrag_server_executable=str(executable),
                lightrag_server_root=str(root),
                lightrag_workspace_runtime_root=str(root / "runtime"),
                lightrag_startup_timeout_seconds=1.0,
                rerank_binding="aliyun",
                rerank_model="qwen3-rerank",
                rerank_api_key="rerank-key",
                rerank_binding_host="https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
                min_rerank_score=0.25,
            )
            manager = LightRagWorkspaceManager(settings)
            backend = {
                "workspace": "kb_rerank",
                "base_url": "http://127.0.0.1:9631",
                "port": 9631,
                "is_legacy": False,
            }

            with (
                patch(
                    "rag_fusion_api.workspace_manager.urlopen",
                    side_effect=[URLError("offline"), URLError("offline"), FakeHealthResponse()],
                ),
                patch("rag_fusion_api.workspace_manager.Popen") as popen,
                patch("rag_fusion_api.workspace_manager.sleep"),
            ):
                process = popen.return_value
                process.poll.return_value = None
                manager.ensure_running(backend)
                manager.close()

            env = popen.call_args.kwargs["env"]
            self.assertEqual(env["RERANK_BINDING"], "aliyun")
            self.assertEqual(env["RERANK_MODEL"], "qwen3-rerank")
            self.assertEqual(env["RERANK_BINDING_API_KEY"], "rerank-key")
            self.assertEqual(
                env["RERANK_BINDING_HOST"],
                "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
            )
            self.assertEqual(env["MIN_RERANK_SCORE"], "0.25")

    def test_dedicated_backend_passes_vlm_process_switch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            executable = root / "lightrag-server.exe"
            executable.touch()
            settings = Settings(
                lightrag_server_executable=str(executable),
                lightrag_server_root=str(root),
                lightrag_workspace_runtime_root=str(root / "runtime"),
                lightrag_startup_timeout_seconds=1.0,
                lightrag_vlm_process_enable=True,
            )
            manager = LightRagWorkspaceManager(settings)
            backend = {
                "workspace": "kb_vlm",
                "base_url": "http://127.0.0.1:9632",
                "port": 9632,
                "is_legacy": False,
            }

            with (
                patch(
                    "rag_fusion_api.workspace_manager.urlopen",
                    side_effect=[URLError("offline"), URLError("offline"), FakeHealthResponse()],
                ),
                patch("rag_fusion_api.workspace_manager.Popen") as popen,
                patch("rag_fusion_api.workspace_manager.sleep"),
            ):
                process = popen.return_value
                process.poll.return_value = None
                manager.ensure_running(backend)
                manager.close()

            env = popen.call_args.kwargs["env"]
            self.assertEqual(env["VLM_PROCESS_ENABLE"], "true")

    def test_stop_terminates_owned_dedicated_workspace_and_closes_log(self):
        manager = LightRagWorkspaceManager(Settings())
        process = unittest.mock.Mock()
        process.poll.return_value = None
        log_handle = unittest.mock.Mock()
        manager._processes["kb_stop"] = process
        manager._logs["kb_stop"] = log_handle

        manager.stop(
            {
                "workspace": "kb_stop",
                "base_url": "http://127.0.0.1:9633",
                "port": 9633,
                "is_legacy": False,
            }
        )

        process.terminate.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=10)
        log_handle.close.assert_called_once_with()
        self.assertNotIn("kb_stop", manager._processes)
        self.assertNotIn("kb_stop", manager._logs)


if __name__ == "__main__":
    unittest.main()
