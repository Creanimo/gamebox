#!/usr/bin/env python3
import json
import os
import struct
import sys
import zlib
from pathlib import Path

import gamebox_library

MANAGED_TAG = "gamebox"


def read_cstring(data, pos):
    end = data.index(b"\x00", pos)
    return data[pos:end].decode("utf-8", errors="replace"), end + 1


def parse_object(data, pos):
    obj = {}
    while pos < len(data):
        type_byte = data[pos]
        pos += 1
        if type_byte == 0x08:
            break
        name, pos = read_cstring(data, pos)
        if type_byte == 0x00:
            value, pos = parse_object(data, pos)
        elif type_byte == 0x01:
            value, pos = read_cstring(data, pos)
        elif type_byte == 0x02:
            value = struct.unpack("<I", data[pos:pos + 4])[0]
            pos += 4
        else:
            raise ValueError(f"unknown VDF field type {type_byte:#x}")
        obj[name] = value
    return obj, pos


def read_shortcuts(path):
    if not path.exists():
        return {}
    data = path.read_bytes()
    if not data:
        return {}
    if data[0:1] != b"\x00":
        raise ValueError(f"{path} is not a binary VDF file")
    _, pos = read_cstring(data, 1)
    shortcuts, _ = parse_object(data, pos)
    return shortcuts


def serialize_object(obj):
    out = b""
    for key, value in obj.items():
        encoded_key = key.encode("utf-8") + b"\x00"
        if isinstance(value, dict):
            out += b"\x00" + encoded_key + serialize_object(value) + b"\x08"
        elif isinstance(value, str):
            out += b"\x01" + encoded_key + value.encode("utf-8") + b"\x00"
        elif isinstance(value, int):
            out += b"\x02" + encoded_key + struct.pack("<I", value & 0xFFFFFFFF)
        else:
            raise TypeError(f"unsupported value for {key}")
    return out


def serialize_shortcuts(shortcuts):
    return b"\x00shortcuts\x00" + serialize_object(shortcuts) + b"\x08\x08"


def write_shortcuts(path, shortcuts):
    data = serialize_shortcuts(shortcuts)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def shortcut_appid(exe_field, app_name):
    crc = zlib.crc32((exe_field + app_name).encode("utf-8")) & 0xFFFFFFFF
    return crc | 0x80000000


def load_config():
    candidates = []
    if os.environ.get("GAMEBOX_ROM_CONFIG"):
        candidates.append(Path(os.environ["GAMEBOX_ROM_CONFIG"]))
    candidates.append(Path("/etc/gamebox/rom-systems.json"))
    candidates.append(Path("/usr/share/gamebox/rom-systems.json"))
    for candidate in candidates:
        if candidate.exists():
            return json.loads(candidate.read_text())
    raise FileNotFoundError("rom-systems.json not found")


def steam_userdir(config):
    if os.environ.get("GAMEBOX_STEAM_USERDATA"):
        return Path(os.environ["GAMEBOX_STEAM_USERDATA"])
    home = Path.home()
    flatpak_id = config["steam_flatpak_id"]
    roots = [
        home / ".var/app" / flatpak_id / ".local/share/Steam",
        home / ".var/app" / flatpak_id / ".steam/steam",
        home / ".local/share/Steam",
    ]
    for root in roots:
        userdata = root / "userdata"
        if not userdata.is_dir():
            continue
        for entry in sorted(userdata.iterdir()):
            if entry.is_dir() and entry.name.isdigit() and (entry / "config").is_dir():
                return entry
    return None


def build_entry(system, rom):
    exe_field = f'"{system["exe"]}"'
    app_name = rom.stem.replace("_", " ").strip()
    values = {"rom": str(rom), "app": system.get("app", "")}
    if system.get("core"):
        core = Path.home() / ".var/app" / system["app"] / "config/retroarch/cores" / system["core"]
        if not core.exists():
            return None, f"core {core} not installed; skipping {rom.name}"
        values["core"] = str(core)
    entry = {
        "appid": shortcut_appid(exe_field, app_name),
        "AppName": app_name,
        "Exe": exe_field,
        "StartDir": f'"{rom.parent}"',
        "icon": "",
        "ShortcutPath": "",
        "LaunchOptions": system["launch"].format(**values),
        "IsHidden": 0,
        "AllowDesktopConfig": 1,
        "AllowOverlay": 1,
        "OpenVR": 0,
        "Devkit": 0,
        "DevkitGameID": "",
        "DevkitOverrideAppID": 0,
        "LastPlayTime": 0,
        "FlatpakAppID": "",
        "tags": {"0": MANAGED_TAG},
    }
    return entry, None


def main():
    config = load_config()
    try:
        library = gamebox_library.resolve_library(default_rom_root=config["rom_root"], provision_internal=False)
        rom_systems = config["systems"] if library.requires_marker else ()
        gamebox_library.validate_library(library, rom_systems)
    except gamebox_library.LibraryUnavailable as exc:
        print(f"gamebox-rom-scan: library unavailable: {exc}; shortcuts were not changed", file=sys.stderr)
        return 1
    rom_root = library.rom_root
    userdir = steam_userdir(config)
    if userdir is None:
        print("gamebox-rom-scan: Steam userdata not found yet; retrying on next login")
        return 0
    shortcuts_path = userdir / "config" / "shortcuts.vdf"
    existing = read_shortcuts(shortcuts_path)
    preserved = []
    previous_managed = {}
    for entry in existing.values():
        if not isinstance(entry, dict):
            continue
        tags = entry.get("tags", {})
        tag_values = tags.values() if isinstance(tags, dict) else []
        if MANAGED_TAG in tag_values:
            previous_managed[entry.get("appid")] = entry
        else:
            preserved.append(entry)
    generated = []
    warnings = set()
    for system_name, system in config["systems"].items():
        folder = rom_root / system_name
        if not folder.is_dir():
            continue
        extensions = {ext.lower() for ext in system["extensions"]}
        for rom in sorted(folder.iterdir()):
            if not rom.is_file() or rom.suffix.lower() not in extensions:
                continue
            entry, warning = build_entry(system, rom)
            if warning:
                if warning not in warnings:
                    print(f"gamebox-rom-scan: {warning}", file=sys.stderr)
                    warnings.add(warning)
                continue
            old = previous_managed.get(entry["appid"])
            if old:
                entry["LastPlayTime"] = old.get("LastPlayTime", 0)
                entry["icon"] = old.get("icon", "")
            generated.append(entry)
    ordered = preserved + generated
    shortcuts = {str(index): entry for index, entry in enumerate(ordered)}
    new_data = serialize_shortcuts(shortcuts)
    if shortcuts_path.exists():
        existing_data = shortcuts_path.read_bytes()
        if existing_data == new_data:
            print(f"gamebox-rom-scan: {len(generated)} ROM shortcuts unchanged; skipping write")
            return 0
        backup = shortcuts_path.with_name("shortcuts.vdf.gamebox-bak")
        if not backup.exists():
            backup.write_bytes(existing_data)
    write_shortcuts(shortcuts_path, shortcuts)
    print(f"gamebox-rom-scan: wrote {len(generated)} ROM shortcuts to {shortcuts_path}")
    return 0


def self_test():
    import shutil
    import tempfile
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for key in (
            "COUCHPOTATO_CONFIG",
            "COUCHPOTATO_ROM_ROOT",
            "GAMEBOX_ROM_ROOT",
            "GAMEBOX_LIBRARY_ROOT",
            "GAMEBOX_LIBRARY_ID",
            "GAMEBOX_LIBRARY_DEVICE_UUID",
        ):
            os.environ.pop(key, None)
        if not os.environ.get("GAMEBOX_ROM_CONFIG"):
            bundled_config = Path(__file__).resolve().parent.parent / "share/gamebox/rom-systems.json"
            if bundled_config.exists():
                os.environ["GAMEBOX_ROM_CONFIG"] = str(bundled_config)
        os.environ["HOME"] = str(root / "home")
        rom_root = root / "ROMs"
        for system, name in [("gba", "Test Game.gba"), ("n64", "Test 64.z64"), ("ps2", "Test PS2.iso"), ("wii", "Test Wii.rvz")]:
            folder = rom_root / system
            folder.mkdir(parents=True)
            (folder / name).write_bytes(b"rom")
        core_dir = Path.home() / ".var/app/org.libretro.RetroArch/config/retroarch/cores"
        core_dir.mkdir(parents=True)
        for core in ["mgba_libretro.so", "mupen64plus_next_libretro.so"]:
            (core_dir / core).write_bytes(b"core")
        userdata = root / "userdata" / "12345"
        userdata.mkdir(parents=True)
        config = load_config()
        config["rom_root"] = str(rom_root)
        config_path = root / "rom-systems.json"
        config_path.write_text(json.dumps(config))
        os.environ["GAMEBOX_ROM_CONFIG"] = str(config_path)
        os.environ["GAMEBOX_STEAM_USERDATA"] = str(userdata)
        assert zlib.crc32(b"123456789") & 0xFFFFFFFF == 0xCBF43926
        assert main() == 0
        shortcuts_path = userdata / "config" / "shortcuts.vdf"
        shortcuts = read_shortcuts(shortcuts_path)
        assert len(shortcuts) == 4, f"expected 4 shortcuts, got {len(shortcuts)}"
        for entry in shortcuts.values():
            assert entry["appid"] == shortcut_appid(entry["Exe"], entry["AppName"])
            assert MANAGED_TAG in entry["tags"].values()
            assert entry["LaunchOptions"]
        shortcuts["99"] = {"appid": 42, "AppName": "Manual Shortcut", "Exe": '"/bin/true"', "tags": {}}
        write_shortcuts(shortcuts_path, shortcuts)
        assert main() == 0
        again = read_shortcuts(shortcuts_path)
        names = [entry["AppName"] for entry in again.values()]
        assert "Manual Shortcut" in names, "unmanaged shortcut was not preserved"
        assert len(again) == 5, f"expected 5 shortcuts after rescan, got {len(again)}"
        assert len([n for n in names if n.startswith("Test")]) == 4, "managed shortcuts duplicated"

        before_bytes = shortcuts_path.read_bytes()
        before_mtime = shortcuts_path.stat().st_mtime_ns
        assert main() == 0, "rescan with no changes should succeed"
        assert shortcuts_path.read_bytes() == before_bytes, "unchanged rescan altered bytes"
        assert shortcuts_path.stat().st_mtime_ns == before_mtime, "unchanged rescan rewrote the file"

        protected = shortcuts_path.read_bytes()
        os.environ["COUCHPOTATO_ROM_ROOT"] = str(root / "missing" / "ROMs")
        assert main() == 1, "missing legacy ROM directory should refuse the scan"
        assert shortcuts_path.read_bytes() == protected, "missing legacy ROM directory changed shortcuts"

        library_root = root / "library"
        library_roms = library_root / "ROMs"
        shutil.copytree(rom_root, library_roms)
        marker_path = library_root / ".gamebox-library"
        marker_path.write_text(json.dumps({"format_version": 1, "library_id": "library-one"}))
        settings_path = root / "settings.json"
        settings_path.write_text(json.dumps({
            "config_version": 1,
            "library_root": str(library_root),
            "library_id": "library-one",
        }))
        os.environ["COUCHPOTATO_CONFIG"] = str(settings_path)
        os.environ.pop("COUCHPOTATO_ROM_ROOT", None)
        assert main() == 0, "valid version 1 library should scan"
        scanned = read_shortcuts(shortcuts_path)
        assert len(scanned) == 5, "valid library scan changed the shortcut count"
        managed = [entry for entry in scanned.values() if entry["AppName"].startswith("Test")]
        assert all(str(library_roms) in entry["LaunchOptions"] for entry in managed), "ROM path was not derived from library_root"

        protected = shortcuts_path.read_bytes()
        shutil.rmtree(library_roms / "ps2")
        assert main() == 1, "incomplete library layout should refuse the scan"
        assert shortcuts_path.read_bytes() == protected, "incomplete library layout changed shortcuts"
        shutil.copytree(rom_root / "ps2", library_roms / "ps2")
        settings = json.loads(settings_path.read_text())
        settings["library_device_uuid"] = "expected-uuid"
        settings_path.write_text(json.dumps(settings))
        with patch("gamebox_library.filesystem_uuid", return_value="actual-uuid"):
            assert main() == 1, "wrong filesystem UUID should refuse the scan"
            assert shortcuts_path.read_bytes() == protected, "wrong filesystem UUID changed shortcuts"
        with patch("gamebox_library.os.access", return_value=False):
            assert main() == 1, "unusable permissions should refuse the scan"
            assert shortcuts_path.read_bytes() == protected, "unusable permissions changed shortcuts"
        marker_path.unlink()
        assert main() == 1, "missing library marker should refuse the scan"
        assert shortcuts_path.read_bytes() == protected, "missing library marker changed shortcuts"
        marker_path.write_text(json.dumps({"format_version": 1, "library_id": "different-library"}))
        assert main() == 1, "mismatched library ID should refuse the scan"
        assert shortcuts_path.read_bytes() == protected, "mismatched library ID changed shortcuts"
        settings_path.write_text("{")
        assert main() == 1, "invalid settings should refuse the scan"
        assert shortcuts_path.read_bytes() == protected, "invalid settings changed shortcuts"
    print("gamebox-rom-scan self-test OK")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--self-test":
        self_test()
    else:
        sys.exit(main())
