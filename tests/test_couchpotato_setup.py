import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers

cp = helpers.load_couchpotato()


class DiscoveryTests(unittest.TestCase):
    def test_sorted_overlay_and_executable_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            system = root / "system"
            user = root / "user"
            helpers.write_script(system / "20-second")
            helpers.write_script(system / "10-first")
            helpers.write_script(system / "30-override", "#!/bin/sh\necho system\n")
            helpers.write_script(user / "30-override", "#!/bin/sh\necho user\n")
            helpers.write_script(user / "05-user-first")
            helpers.write_script(user / "40-not-executable", executable=False)
            helpers.write_script(user / ".hidden")
            with mock.patch.object(cp, "SYSTEM_SCRIPTS_DIR", system), mock.patch.object(cp, "USER_SCRIPTS_DIR", user):
                scripts = cp.discover_scripts()
            self.assertEqual([path.name for path in scripts], ["05-user-first", "10-first", "20-second", "30-override"])
            override = scripts[-1]
            self.assertEqual(override.parent, user)

    def test_explicit_scripts_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            helpers.write_script(Path(tmp) / "10-only")
            scripts = cp.discover_scripts(tmp)
            self.assertEqual([path.name for path in scripts], ["10-only"])


class ProtocolTests(unittest.TestCase):
    def test_parse_event_variants(self):
        self.assertEqual(cp.parse_event('{"event":"goal","message":"hi"}'), {"event": "goal", "message": "hi"})
        self.assertEqual(cp.parse_event("plain text"), {"event": "progress", "message": "plain text"})
        self.assertEqual(cp.parse_event('{"event":"unknown"}')["event"], "progress")
        self.assertEqual(cp.parse_event('["not", "a", "dict"]')["event"], "progress")

    def test_execute_scripts_stops_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "marker"
            first = helpers.write_script(root / "10-ok", "#!/bin/sh\nprintf '{\"event\":\"goal\",\"message\":\"working\"}\\n'\n")
            failing = helpers.write_script(root / "20-fail", "#!/bin/sh\nprintf '{\"event\":\"failure\",\"message\":\"boom\"}\\n'\nexit 1\n")
            helpers.write_script(root / "30-never", f"#!/bin/sh\ntouch {marker}\n")
            events = []
            failed_index, message = cp.execute_scripts([first, failing, root / "30-never"], 0, events.append)
            self.assertEqual(failed_index, 1)
            self.assertEqual(message, "boom")
            self.assertFalse(marker.exists())
            self.assertTrue(any(event["type"] == "done" and not event["success"] for event in events))

    def test_plain_output_is_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = helpers.write_script(Path(tmp) / "10-plain", "#!/bin/sh\necho hello\n")
            events = []
            failed_index, _ = cp.execute_scripts([script], 0, events.append)
            self.assertIsNone(failed_index)
            progress = [event for event in events if event["type"] == "event"]
            self.assertEqual(progress[0]["event"]["event"], "progress")
            self.assertEqual(progress[0]["event"]["message"], "hello")

    def test_handoff_suppressed_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            failing = helpers.write_script(root / "10-fail", "#!/bin/sh\nexit 1\n")
            marker = root / "handoff"
            with contextlib.redirect_stderr(io.StringIO()):
                result = cp.run_text([failing], f"touch {marker}", 0)
            self.assertEqual(result, 1)
            self.assertFalse(marker.exists())

    def test_handoff_runs_on_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = helpers.write_script(Path(tmp) / "10-ok")
            self.assertEqual(cp.run_text([script], "/bin/true", 0), 0)


class ConfigTests(unittest.TestCase):
    def test_config_roundtrip_and_invalid_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with mock.patch.dict(os.environ, {"COUCHPOTATO_CONFIG": str(path)}):
                cp.save_config({"rom_root": "/tmp/roms", "countdown_seconds": 5})
                self.assertEqual(cp.load_config()["rom_root"], "/tmp/roms")
                self.assertEqual(cp.load_config()["countdown_seconds"], 5)
                path.write_text("not json")
                self.assertEqual(cp.load_config(), {})

    def test_folder_entries_include_subfolders_and_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            (root / "another").mkdir()
            (root / "file.rom").write_text("rom")
            entries = cp.list_folder_entries(root)
            self.assertEqual(entries[0][0], "select")
            self.assertTrue(any(entry[0] == "parent" for entry in entries))
            labels = [entry[1] for entry in entries]
            self.assertIn("sub/", labels)
            self.assertIn("another/", labels)
            self.assertNotIn("file.rom", labels)

    def test_mapping_summary_uses_labels(self):
        mapping = {"systems": {"gba": {"label": "RetroArch (mGBA)"}, "wii": {"exe": "/usr/bin/dolphin-emu"}}}
        self.assertEqual(cp.mapping_summary(mapping), ["GBA -> RetroArch (mGBA)", "WII -> /usr/bin/dolphin-emu"])

    def test_export_rom_root_sets_both_variables(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            cp.export_rom_root("/tmp/roms")
            self.assertEqual(os.environ["COUCHPOTATO_ROM_ROOT"], "/tmp/roms")
            self.assertEqual(os.environ["GAMEBOX_ROM_ROOT"], "/tmp/roms")

    def test_resolve_text_rom_root_default_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with mock.patch.dict(os.environ, {"COUCHPOTATO_CONFIG": str(path)}), mock.patch.object(sys.stdin, "isatty", return_value=False):
                config = {}
                self.assertEqual(cp.resolve_text_rom_root(config, None, False), cp.DEFAULT_ROM_ROOT)
                self.assertEqual(config["rom_root"], cp.DEFAULT_ROM_ROOT)
                self.assertEqual(cp.resolve_text_rom_root(config, "/mnt/games", False), "/mnt/games")
                self.assertEqual(json.loads(path.read_text())["rom_root"], "/mnt/games")

    def test_main_list_and_config_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            helpers.write_script(root / "10-check")
            config_path = root / "config.json"
            output = io.StringIO()
            with mock.patch.dict(os.environ, {"COUCHPOTATO_CONFIG": str(config_path)}), contextlib.redirect_stdout(output):
                self.assertEqual(cp.main(["couchpotato-setup", "list", "--scripts-dir", str(root)]), 0)
                cp.save_config({"rom_root": "/tmp/roms"})
                self.assertEqual(cp.main(["couchpotato-setup", "config"]), 0)
            self.assertIn("10-check", output.getvalue())
            self.assertIn("/tmp/roms", output.getvalue())


if __name__ == "__main__":
    unittest.main()
