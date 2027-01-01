import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import helpers

rs = helpers.load_rom_scan()

ENV_KEYS = [
    "HOME",
    "GAMEBOX_ROM_CONFIG",
    "GAMEBOX_STEAM_USERDATA",
    "GAMEBOX_ROM_ROOT",
    "COUCHPOTATO_ROM_ROOT",
]


class RomScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_env = {key: os.environ.get(key) for key in ENV_KEYS}
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        self.home = self.root / "home"
        self.userdata = self.root / "userdata" / "1"
        (self.userdata / "config").mkdir(parents=True)
        self.rom_root = self.root / "ROMs"
        self.config = json.loads((helpers.ROOT / "files/system/usr/share/gamebox/rom-systems.json").read_text())
        self.config["rom_root"] = str(self.rom_root)
        self.config_path = self.root / "rom-systems.json"
        self.config_path.write_text(json.dumps(self.config))
        os.environ["HOME"] = str(self.home)
        os.environ["GAMEBOX_ROM_CONFIG"] = str(self.config_path)
        os.environ["GAMEBOX_STEAM_USERDATA"] = str(self.userdata)

    def tearDown(self):
        for key in ENV_KEYS:
            os.environ.pop(key, None)
            if self.old_env[key] is not None:
                os.environ[key] = self.old_env[key]
        self.tmp.cleanup()

    def make_rom(self, system, name):
        folder = self.rom_root / system
        folder.mkdir(parents=True, exist_ok=True)
        rom = folder / name
        rom.write_bytes(b"rom")
        return rom

    def make_cores(self):
        core_dir = self.home / ".var/app/org.libretro.RetroArch/config/retroarch/cores"
        core_dir.mkdir(parents=True, exist_ok=True)
        for core in ["mgba_libretro.so", "mupen64plus_next_libretro.so"]:
            (core_dir / core).write_bytes(b"core")
        return core_dir

    def test_appid_matches_srm_vector(self):
        self.assertEqual(rs.shortcut_appid("", "123456789"), 0xCBF43926)
        self.assertEqual(rs.shortcut_appid("1234", "56789"), 0xCBF43926)
        self.assertEqual(rs.shortcut_appid("", "123456789") - 2**32, -873187034)
        for exe, name in [('"C:\\Emu\\emu.exe"', "Some Game"), ("/usr/bin/retroarch", "Another Game"), ("", "")]:
            appid = rs.shortcut_appid(exe, name)
            self.assertGreaterEqual(appid, 0x80000000)
            self.assertLessEqual(appid, 0xFFFFFFFF)

    def test_vdf_roundtrip(self):
        path = self.root / "shortcuts.vdf"
        shortcuts = {
            "0": {
                "appid": 0xCBF43926,
                "AppName": "Game ✨",
                "Exe": '"/usr/bin/flatpak"',
                "LaunchOptions": "run app",
                "IsHidden": 0,
                "tags": {"0": "gamebox"},
            }
        }
        rs.write_shortcuts(path, shortcuts)
        self.assertEqual(rs.read_shortcuts(path), shortcuts)

    def test_main_generates_and_preserves_unmanaged_and_playtime(self):
        self.make_cores()
        gba_rom = self.make_rom("gba", "zelda.gba")
        wii_rom = self.make_rom("wii", "mario.rvz")
        wii_entry, warning = rs.build_entry(self.config["systems"]["wii"], wii_rom)
        self.assertIsNone(warning)
        wii_entry["LastPlayTime"] = 99
        wii_entry["icon"] = "old.png"
        unmanaged = {"appid": 42, "AppName": "Manual", "Exe": '"/bin/true"', "tags": {}}
        shortcuts_path = self.userdata / "config" / "shortcuts.vdf"
        rs.write_shortcuts(shortcuts_path, {"0": unmanaged, "1": wii_entry})
        self.assertEqual(rs.main(), 0)
        shortcuts = rs.read_shortcuts(shortcuts_path)
        entries = list(shortcuts.values())
        self.assertIn("Manual", [entry["AppName"] for entry in entries])
        regenerated = [entry for entry in entries if entry["appid"] == wii_entry["appid"]]
        self.assertEqual(len(regenerated), 1)
        self.assertEqual(regenerated[0]["LastPlayTime"], 99)
        self.assertEqual(regenerated[0]["icon"], "old.png")
        self.assertTrue(any(entry["AppName"] == "zelda" for entry in entries))
        self.assertTrue((self.userdata / "config" / "shortcuts.vdf.gamebox-bak").exists())
        self.assertTrue(gba_rom.exists())

    def test_missing_core_skips_rom_with_warning(self):
        core_dir = self.make_cores()
        (core_dir / "mgba_libretro.so").unlink()
        self.make_rom("gba", "zelda.gba")
        self.make_rom("wii", "mario.rvz")
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(rs.main(), 0)
        self.assertIn("not installed", errors.getvalue())
        shortcuts = rs.read_shortcuts(self.userdata / "config" / "shortcuts.vdf")
        names = [entry["AppName"] for entry in shortcuts.values()]
        self.assertNotIn("zelda", names)
        self.assertIn("mario", names)

    def test_couchpotato_rom_root_alias(self):
        self.make_cores()
        alias = self.root / "alias"
        alias_rom = alias / "wii" / "alias.rvz"
        alias_rom.parent.mkdir(parents=True)
        alias_rom.write_bytes(b"rom")
        os.environ["COUCHPOTATO_ROM_ROOT"] = str(alias)
        self.assertEqual(rs.main(), 0)
        shortcuts = rs.read_shortcuts(self.userdata / "config" / "shortcuts.vdf")
        entry = next(iter(shortcuts.values()))
        self.assertIn(str(alias_rom), entry["LaunchOptions"])

    def test_invalid_existing_vdf_is_not_overwritten(self):
        shortcuts_path = self.userdata / "config" / "shortcuts.vdf"
        shortcuts_path.write_bytes(b"not a vdf")
        with self.assertRaises(ValueError):
            rs.main()
        self.assertEqual(shortcuts_path.read_bytes(), b"not a vdf")

    def test_missing_steam_userdata_retries_later(self):
        os.environ.pop("GAMEBOX_STEAM_USERDATA")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(rs.main(), 0)
        self.assertIn("not found yet", output.getvalue())
        self.assertFalse((self.userdata / "config" / "shortcuts.vdf").exists())


if __name__ == "__main__":
    unittest.main()
