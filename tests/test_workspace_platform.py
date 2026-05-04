from __future__ import annotations

import contextlib
import json
import os
import shutil
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from adapters.shared.adapter_contract import validate_adapter_contract
from workspace_platform import manifests as manifests_mod
from workspace_platform import paths as paths_mod
from workspace_platform import settings as settings_mod

WORKSPACE_TEMP_ROOT = Path.cwd() / "tmp_test_workspace"
WORKSPACE_TEMP_ROOT.mkdir(parents=True, exist_ok=True)


@contextlib.contextmanager
def _temporary_workspace_dir():
    root = (WORKSPACE_TEMP_ROOT / f"case_{uuid.uuid4().hex}").resolve()
    root.mkdir(parents=True, exist_ok=True)
    try:
        yield str(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)


class WorkspacePlatformSettingsTests(unittest.TestCase):
    def test_ensure_settings_file_copies_template_payload(self) -> None:
        with _temporary_workspace_dir() as tmp_dir:
            root = Path(tmp_dir)
            template_path = root / "ow_settings.json"
            local_path = root / "ow_settings.local.json"
            template_payload = {
                "ai": {
                    "api_key": "",
                    "base_url": "https://template.example/v1",
                    "model": "template-model",
                }
            }
            template_path.write_text(json.dumps(template_payload, ensure_ascii=False, indent=2), encoding="utf-8")

            with patch.object(settings_mod, "SETTINGS_TEMPLATE_FILE", str(template_path)), patch.object(
                settings_mod, "SETTINGS_FILE", str(local_path)
            ):
                created_path = settings_mod.ensure_settings_file()

            self.assertEqual(str(local_path.resolve()), created_path)
            self.assertTrue(local_path.exists())
            self.assertEqual(json.loads(local_path.read_text(encoding="utf-8")), template_payload)

    def test_load_settings_prefers_local_then_env(self) -> None:
        with _temporary_workspace_dir() as tmp_dir:
            root = Path(tmp_dir)
            template_path = root / "ow_settings.json"
            local_path = root / "ow_settings.local.json"
            template_path.write_text(
                json.dumps(
                    {
                        "ai": {
                            "api_key": "",
                            "base_url": "https://template.example/v1",
                            "model": "template-model",
                        }
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            local_path.write_text(
                json.dumps(
                    {
                        "ai": {
                            "api_key": "local-key",
                            "model": "local-model",
                        }
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            with patch.object(settings_mod, "SETTINGS_TEMPLATE_FILE", str(template_path)), patch.object(
                settings_mod, "SETTINGS_FILE", str(local_path)
            ), patch.dict(os.environ, {"OW_AI_API_KEY": "env-key"}, clear=False):
                loaded = settings_mod.load_settings()

            self.assertEqual("env-key", loaded["ai"]["api_key"])
            self.assertEqual("local-model", loaded["ai"]["model"])
            self.assertEqual("https://template.example/v1", loaded["ai"]["base_url"])


class WorkspacePlatformManifestTests(unittest.TestCase):
    def test_save_game_configs_persists_overrides_only(self) -> None:
        with _temporary_workspace_dir() as tmp_dir:
            root = Path(tmp_dir)
            adapters_dir = root / "adapters"
            adapter_dir = adapters_dir / "test_adapter"
            adapter_dir.mkdir(parents=True, exist_ok=True)
            manifest_path = adapter_dir / manifests_mod.ADAPTER_MANIFEST_FILENAME
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "discoverable": True,
                        "adapter_id": "test_adapter",
                        "game_name": "Test Game",
                        "default_config": {
                            "script_path": str((root / "main.py").resolve()),
                            "save_dir": "",
                            "adapter_dir": str(adapter_dir.resolve()),
                            "role_card": "base role",
                            "model": "",
                            "request_visible_messages": "",
                            "persisted_visible_messages": "",
                            "restored_visible_messages": "",
                            "enable_voice_input": False,
                            "enable_voice_output": False,
                            "enable_vision": True,
                            "interaction_mode": "advisor",
                            "spoiler_level": "normal",
                            "action_permission": "analysis_only",
                            "enable_session_summary": True,
                            "status": "ready",
                        },
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            output_path = root / "games_manager_config.json"

            with patch.object(manifests_mod, "ADAPTERS_DIR", adapters_dir), patch.object(
                manifests_mod, "LAUNCHER_CONFIG_FILE", str(output_path)
            ):
                manifests_mod.save_game_configs(
                    {
                        "Test Game": {
                            "role_card": "custom role",
                            "enable_voice_output": True,
                            "interaction_mode": "coach",
                        }
                    }
                )
                stored_payload = json.loads(output_path.read_text(encoding="utf-8"))

            self.assertEqual(
                {
                    "Test Game": {
                        "role_card": "custom role",
                        "enable_voice_output": True,
                        "interaction_mode": "coach",
                    }
                },
                stored_payload,
            )


class WorkspacePlatformPathTests(unittest.TestCase):
    def test_adapter_runtime_helpers_create_and_resolve_under_runtime_dir(self) -> None:
        with _temporary_workspace_dir() as tmp_dir:
            adapter_dir = Path(tmp_dir) / "demo_adapter"
            adapter_dir.mkdir(parents=True, exist_ok=True)

            runtime_dir = Path(paths_mod.get_adapter_runtime_dir(str(adapter_dir), create=True))
            runtime_file = Path(paths_mod.get_adapter_runtime_file(str(adapter_dir), "artifact.json"))
            runtime_subdir = Path(
                paths_mod.get_adapter_runtime_subdir(str(adapter_dir), "reports", create=True)
            )

            self.assertEqual((adapter_dir / "runtime").resolve(), runtime_dir)
            self.assertTrue(runtime_dir.is_dir())
            self.assertEqual((runtime_dir / "artifact.json").resolve(), runtime_file)
            self.assertEqual((runtime_dir / "reports").resolve(), runtime_subdir)
            self.assertTrue(runtime_subdir.is_dir())

    def test_runtime_data_subdir_helper_creates_requested_directory(self) -> None:
        with _temporary_workspace_dir() as tmp_dir:
            runtime_data_root = Path(tmp_dir) / "runtime_data"
            with patch.object(paths_mod, "RUNTIME_DATA_PATH", runtime_data_root):
                output_dir = Path(paths_mod.get_runtime_data_subdir("dashboards", "sts2", create=True))

            self.assertEqual((runtime_data_root / "dashboards" / "sts2").resolve(), output_dir)
            self.assertTrue(output_dir.is_dir())


class WorkspacePlatformContractTests(unittest.TestCase):
    def test_validate_adapter_contract_can_skip_live_diagnostics(self) -> None:
        with _temporary_workspace_dir() as tmp_dir:
            adapter_dir = Path(tmp_dir) / "demo_adapter"
            skills_dir = adapter_dir / "skills"
            skills_dir.mkdir(parents=True, exist_ok=True)
            (skills_dir / "skills.py").write_text(
                "\n".join(
                    [
                        'WINDOW_TITLE = "Demo"',
                        "TOOLS = []",
                        "def collect_adapter_diagnostics(**_kwargs):",
                        '    return [("error", "live diagnostic failed")]',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            offline_report = validate_adapter_contract(str(adapter_dir), run_adapter_diagnostics=False)
            live_report = validate_adapter_contract(str(adapter_dir), run_adapter_diagnostics=True)

            offline_messages = [message for _level, message in offline_report.get("diagnostics", [])]
            live_messages = [message for _level, message in live_report.get("diagnostics", [])]

            self.assertNotIn("live diagnostic failed", offline_messages)
            self.assertIn("live diagnostic failed", live_messages)


if __name__ == "__main__":
    unittest.main()
