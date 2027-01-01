#!/usr/bin/env python3
import json
import os
import struct
import sys
import zlib
from pathlib import Path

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


def write_shortcuts(path, shortcuts):
    data = b"\x00shortcuts\x00" + serialize_object(shortcuts) + b"\x08\x08"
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
    rom_root = Path(os.environ.get("COUCHPOTATO_ROM_ROOT") or os.environ.get("GAMEBOX_ROM_ROOT") or config["rom_root"])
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
    backup = shortcuts_path.with_name("shortcuts.vdf.gamebox-bak")
    if shortcuts_path.exists() and not backup.exists():
        backup.write_bytes(shortcuts_path.read_bytes())
    write_shortcuts(shortcuts_path, shortcuts)
    print(f"gamebox-rom-scan: wrote {len(generated)} ROM shortcuts to {shortcuts_path}")
    return 0


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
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
    print("gamebox-rom-scan self-test OK")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--self-test":
        self_test()
    else:
        sys.exit(main())
