#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import uuid as uuid_module
from dataclasses import dataclass
from pathlib import Path

CONFIG_VERSION = 1
MARKER_FORMAT_VERSION = 1
MARKER_NAME = ".gamebox-library"
LIBRARY_ROOT_ENV = "GAMEBOX_LIBRARY_ROOT"
LIBRARY_ID_ENV = "GAMEBOX_LIBRARY_ID"
LIBRARY_UUID_ENV = "GAMEBOX_LIBRARY_DEVICE_UUID"
ROM_ROOT_ENV_VARS = ("COUCHPOTATO_ROM_ROOT", "GAMEBOX_ROM_ROOT")
LIBRARY_SETTING_KEYS = ("library_root", "library_device_uuid", "library_id")
INTERNAL_LIBRARY_ROOT = "/var/home/gamebox/GameboxLibrary"
LEGACY_DEFAULT_ROM_ROOT = "/var/home/gamebox/Emulation/ROMs"
LIBRARY_SUBDIRS = ("ROMs/gba", "ROMs/n64", "ROMs/ps2", "ROMs/wii", "Steam", "Movies", "TV", "Music")


class LibraryUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Library:
    root: Path
    rom_root: Path
    library_id: str | None = None
    device_uuid: str | None = None
    requires_marker: bool = False


def generate_library_id():
    return uuid_module.uuid4().hex


def write_marker(root, library_id):
    marker_path = Path(root) / MARKER_NAME
    marker_path.write_text(json.dumps({
        "format_version": MARKER_FORMAT_VERSION,
        "library_id": library_id,
    }, indent=2) + "\n")


def provision_library(root, library_id=None):
    root = Path(root)
    library_id = library_id or generate_library_id()
    root.mkdir(parents=True, exist_ok=True)
    for subdir in LIBRARY_SUBDIRS:
        (root / subdir).mkdir(parents=True, exist_ok=True)
    marker_path = root / MARKER_NAME
    if marker_path.exists():
        try:
            marker = json.loads(marker_path.read_text())
            if marker.get("library_id"):
                library_id = marker["library_id"]
        except (OSError, json.JSONDecodeError):
            pass
    write_marker(root, library_id)
    return Library(root, root / "ROMs", library_id, None, True)


def ensure_internal_library(environ=None):
    environ = os.environ if environ is None else environ
    root = Path(environ.get("GAMEBOX_INTERNAL_LIBRARY_ROOT", INTERNAL_LIBRARY_ROOT))
    return provision_library(root)


def internal_library_settings(root=None, library_id=None):
    root = Path(root or INTERNAL_LIBRARY_ROOT)
    if library_id is None:
        marker_path = root / MARKER_NAME
        if marker_path.is_file():
            try:
                library_id = json.loads(marker_path.read_text()).get("library_id")
            except (OSError, json.JSONDecodeError):
                library_id = None
        if not library_id:
            library_id = generate_library_id()
            try:
                root.mkdir(parents=True, exist_ok=True)
                write_marker(root, library_id)
            except OSError:
                pass
    return {
        "config_version": CONFIG_VERSION,
        "library_root": str(root),
        "library_id": library_id,
    }


def detect_legacy_rom_content(legacy_root=None, environ=None, max_files=10000):
    environ = os.environ if environ is None else environ
    legacy_root = Path(legacy_root or environ.get("GAMEBOX_LEGACY_ROM_ROOT", LEGACY_DEFAULT_ROM_ROOT))
    if not legacy_root.is_dir():
        return None
    file_count = 0
    truncated = False
    for path in legacy_root.rglob("*"):
        if path.is_file():
            file_count += 1
            if file_count >= max_files:
                truncated = True
                break
    if file_count == 0:
        return None
    result = {"path": str(legacy_root), "file_count": file_count}
    if truncated:
        result["truncated"] = True
    return result


def settings_path():
    return Path(os.environ.get("COUCHPOTATO_CONFIG", Path.home() / ".config/couchpotato-setup/config.json"))


def validate_settings_dict(settings, source="settings"):
    if not isinstance(settings, dict):
        raise LibraryUnavailable(f"{source} must contain a JSON object")
    version = settings.get("config_version", 0)
    if isinstance(version, bool) or not isinstance(version, int) or version not in (0, CONFIG_VERSION):
        raise LibraryUnavailable(f"unsupported config_version in {source}: {version!r}")
    library_keys = [key for key in LIBRARY_SETTING_KEYS if key in settings]
    if library_keys and version != CONFIG_VERSION:
        raise LibraryUnavailable(f"library settings in {source} require config_version {CONFIG_VERSION}")
    if library_keys and "library_root" not in settings:
        raise LibraryUnavailable(f"library settings in {source} require library_root")
    if library_keys:
        library_from_settings(settings)
    return settings


def load_settings(path=None):
    path = Path(path) if path else settings_path()
    if path.is_symlink() and not path.exists():
        raise LibraryUnavailable(f"settings path is a broken symlink: {path}")
    if not path.exists():
        return {}
    try:
        settings = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise LibraryUnavailable(f"could not read settings {path}: {exc}") from exc
    return validate_settings_dict(settings, source=str(path))


def optional_string(settings, key):
    value = settings.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise LibraryUnavailable(f"{key} must be a non-empty string")
    return value


def library_from_settings(settings):
    if "library_root" not in settings:
        return None
    version = settings.get("config_version")
    if isinstance(version, bool) or not isinstance(version, int) or version != CONFIG_VERSION:
        raise LibraryUnavailable(f"library_root requires config_version {CONFIG_VERSION}")
    root_value = optional_string(settings, "library_root")
    if not root_value:
        raise LibraryUnavailable("library_root must be a non-empty string")
    library_id = optional_string(settings, "library_id")
    device_uuid = optional_string(settings, "library_device_uuid")
    if not library_id:
        raise LibraryUnavailable("library_id is required with library_root")
    root = Path(root_value)
    if not root.is_absolute():
        raise LibraryUnavailable("library_root must be an absolute path")
    return Library(root, root / "ROMs", library_id, device_uuid, True)


def settings_for_library(library, device_uuid=None):
    settings = {
        "config_version": CONFIG_VERSION,
        "library_root": str(library.root),
        "library_id": library.library_id,
    }
    if device_uuid:
        settings["library_device_uuid"] = device_uuid
    return settings


def legacy_library(rom_root):
    if not isinstance(rom_root, str) or not rom_root.strip():
        raise LibraryUnavailable("rom_root must be a non-empty string")
    path = Path(rom_root)
    root = path.parent if path.name.lower() == "roms" else path
    return Library(root, path)


def resolve_library(default_rom_root=None, settings=None, environ=None, provision_internal=True):
    environ = os.environ if environ is None else environ
    settings = load_settings() if settings is None else settings
    env_root = environ.get(LIBRARY_ROOT_ENV)
    if env_root:
        root = Path(env_root)
        if not root.is_absolute():
            raise LibraryUnavailable(f"{LIBRARY_ROOT_ENV} must be an absolute path")
        settings_library = library_from_settings(settings)
        matching_settings = settings_library and settings_library.root == root
        library_id = environ.get(LIBRARY_ID_ENV) or (settings_library.library_id if matching_settings else None)
        device_uuid = environ.get(LIBRARY_UUID_ENV) or (settings_library.device_uuid if matching_settings else None)
        if not isinstance(library_id, str) or not library_id.strip():
            raise LibraryUnavailable(f"{LIBRARY_ID_ENV} is required with {LIBRARY_ROOT_ENV}")
        return Library(root, root / "ROMs", library_id, device_uuid, True)
    for key in ROM_ROOT_ENV_VARS:
        if environ.get(key):
            return legacy_library(environ[key])
    configured = library_from_settings(settings)
    if configured:
        return configured
    if settings.get("rom_root"):
        return legacy_library(settings["rom_root"])
    if default_rom_root:
        return legacy_library(default_rom_root)
    if provision_internal:
        return ensure_internal_library(environ)
    raise LibraryUnavailable("no Gamebox Library or ROM folder is configured")


def filesystem_uuid(path):
    try:
        result = subprocess.run(
            ["findmnt", "-no", "UUID", "--target", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise LibraryUnavailable(f"could not identify the filesystem for {path}: {exc}") from exc
    uuid = result.stdout.strip()
    if result.returncode != 0 or not uuid:
        detail = result.stderr.strip() or "findmnt returned no filesystem UUID"
        raise LibraryUnavailable(f"could not identify the filesystem for {path}: {detail}")
    return uuid


def require_access(path):
    if not os.access(path, os.R_OK | os.W_OK | os.X_OK):
        raise LibraryUnavailable(f"library path is not readable, writable, and searchable: {path}")


def validate_library(library, rom_systems=()):
    if not library.root.is_dir():
        raise LibraryUnavailable(f"library root is not an available directory: {library.root}")
    if not library.rom_root.is_dir():
        raise LibraryUnavailable(f"ROM directory is not an available directory: {library.rom_root}")
    require_access(library.root)
    require_access(library.rom_root)
    for system_name in rom_systems:
        system_folder = library.rom_root / system_name
        if not system_folder.is_dir():
            raise LibraryUnavailable(f"ROM system directory is missing: {system_folder}")
        require_access(system_folder)
    if not library.requires_marker:
        return
    marker_path = library.root / MARKER_NAME
    if not marker_path.is_file():
        raise LibraryUnavailable(f"library marker is missing: {marker_path}")
    try:
        marker = json.loads(marker_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise LibraryUnavailable(f"could not read library marker {marker_path}: {exc}") from exc
    marker_version = marker.get("format_version") if isinstance(marker, dict) else None
    if isinstance(marker_version, bool) or not isinstance(marker_version, int) or marker_version != MARKER_FORMAT_VERSION:
        raise LibraryUnavailable(f"unsupported library marker: {marker_path}")
    if not library.library_id or marker.get("library_id") != library.library_id:
        raise LibraryUnavailable(f"library ID does not match: {marker_path}")
    if library.device_uuid:
        actual_uuid = filesystem_uuid(library.root)
        if actual_uuid != library.device_uuid:
            raise LibraryUnavailable(
                f"filesystem UUID does not match for {library.root}: expected {library.device_uuid}, found {actual_uuid}"
            )


def self_test():
    import tempfile
    from unittest.mock import patch

    def expect_unavailable(callback):
        try:
            callback()
        except LibraryUnavailable:
            return
        raise AssertionError("expected LibraryUnavailable")

    def write_marker(root, library_id):
        (root / MARKER_NAME).write_text(json.dumps({
            "format_version": MARKER_FORMAT_VERSION,
            "library_id": library_id,
        }))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        legacy_roms = root / "legacy" / "ROMs"
        legacy_roms.mkdir(parents=True)
        legacy = resolve_library(settings={"rom_root": str(legacy_roms)}, environ={})
        validate_library(legacy)
        assert not legacy.requires_marker
        assert legacy.rom_root == legacy_roms

        library_root = root / "library"
        library_roms = library_root / "ROMs"
        library_roms.mkdir(parents=True)
        (library_roms / "gba").mkdir()
        write_marker(library_root, "library-one")
        settings = {
            "config_version": CONFIG_VERSION,
            "library_root": str(library_root),
            "library_id": "library-one",
        }
        configured = resolve_library(settings=settings, environ={})
        validate_library(configured)
        assert configured.rom_root == library_roms
        assert configured.requires_marker
        validate_library(configured, ["gba"])
        expect_unavailable(lambda: validate_library(configured, ["gba", "missing"]))

        env_configured = resolve_library(
            settings={},
            environ={LIBRARY_ROOT_ENV: str(library_root), LIBRARY_ID_ENV: "library-one"},
        )
        validate_library(env_configured)
        assert env_configured.rom_root == library_roms

        env_legacy = resolve_library(
            settings=settings,
            environ={"COUCHPOTATO_ROM_ROOT": str(legacy_roms)},
        )
        assert not env_legacy.requires_marker
        assert env_legacy.rom_root == legacy_roms

        marker_path = library_root / MARKER_NAME
        marker_path.unlink()
        expect_unavailable(lambda: validate_library(configured))
        write_marker(library_root, "different-library")
        expect_unavailable(lambda: validate_library(configured))
        write_marker(library_root, "library-one")

        uuid_settings = dict(settings, library_device_uuid="expected-uuid")
        uuid_library = resolve_library(settings=uuid_settings, environ={})
        with patch(f"{__name__}.filesystem_uuid", return_value="actual-uuid"):
            expect_unavailable(lambda: validate_library(uuid_library))
        with patch(f"{__name__}.filesystem_uuid", return_value="expected-uuid"):
            validate_library(uuid_library)

        with patch(f"{__name__}.os.access", return_value=False):
            expect_unavailable(lambda: validate_library(configured))

        missing_roms = Library(library_root, library_root / "missing", "library-one", requires_marker=True)
        expect_unavailable(lambda: validate_library(missing_roms))
        expect_unavailable(lambda: validate_library(legacy_library(str(root / "missing" / "ROMs"))))

        invalid_path = root / "invalid.json"
        invalid_path.write_text("{")
        expect_unavailable(lambda: load_settings(invalid_path))
        unsupported_path = root / "unsupported.json"
        unsupported_path.write_text(json.dumps({"config_version": 99}))
        expect_unavailable(lambda: load_settings(unsupported_path))
        unversioned_path = root / "unversioned.json"
        unversioned_path.write_text(json.dumps({"library_root": str(library_root)}))
        expect_unavailable(lambda: load_settings(unversioned_path))
        orphan_path = root / "orphan.json"
        orphan_path.write_text(json.dumps({"config_version": 1, "library_id": "library-one"}))
        expect_unavailable(lambda: load_settings(orphan_path))
        null_root_path = root / "null-root.json"
        null_root_path.write_text(json.dumps({"config_version": 1, "library_root": None, "library_id": "library-one"}))
        expect_unavailable(lambda: load_settings(null_root_path))
        boolean_version_path = root / "boolean-version.json"
        boolean_version_path.write_text(json.dumps({
            "config_version": True,
            "library_root": str(library_root),
            "library_id": "library-one",
        }))
        expect_unavailable(lambda: load_settings(boolean_version_path))
        broken_path = root / "broken.json"
        broken_path.symlink_to(root / "does-not-exist")
        expect_unavailable(lambda: load_settings(broken_path))
        marker_path.write_text(json.dumps({"format_version": True, "library_id": "library-one"}))
        expect_unavailable(lambda: validate_library(configured))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        internal_root = root / "internal-library"
        library = provision_library(internal_root)
        assert library.root == internal_root
        assert library.rom_root == internal_root / "ROMs"
        assert library.requires_marker
        assert library.library_id
        for subdir in LIBRARY_SUBDIRS:
            assert (internal_root / subdir).is_dir(), f"missing {subdir}"
        marker = json.loads((internal_root / MARKER_NAME).read_text())
        assert marker["format_version"] == MARKER_FORMAT_VERSION
        assert marker["library_id"] == library.library_id
        validate_library(library, ["gba", "n64", "ps2", "wii"])

        library2 = provision_library(internal_root)
        assert library2.library_id == library.library_id, "provision should preserve existing library_id"

        fresh_root = root / "fresh-library"
        lib_a = provision_library(fresh_root)
        lib_b = provision_library(fresh_root)
        assert lib_a.library_id == lib_b.library_id

        settings = internal_library_settings(internal_root)
        assert settings["config_version"] == CONFIG_VERSION
        assert settings["library_root"] == str(internal_root)
        assert settings["library_id"] == library.library_id

        resolved = resolve_library(settings={}, environ={"GAMEBOX_INTERNAL_LIBRARY_ROOT": str(root / "auto")}, provision_internal=True)
        assert resolved.root == root / "auto"
        assert resolved.requires_marker
        assert (root / "auto" / MARKER_NAME).is_file()
        validate_library(resolved, ["gba", "n64", "ps2", "wii"])

        expect_unavailable(lambda: resolve_library(settings={}, environ={}, provision_internal=False))

        legacy_dir = root / "legacy-roms"
        legacy_dir.mkdir()
        assert detect_legacy_rom_content(legacy_dir) is None
        (legacy_dir / "game.gba").write_bytes(b"rom")
        detected = detect_legacy_rom_content(legacy_dir)
        assert detected is not None
        assert detected["file_count"] == 1
        assert detect_legacy_rom_content(root / "nonexistent") is None

        new_id = generate_library_id()
        assert isinstance(new_id, str) and len(new_id) == 32
        assert generate_library_id() != new_id

        corrupt_root = root / "corrupt-marker"
        corrupt_root.mkdir()
        (corrupt_root / MARKER_NAME).write_text("not json!!!")
        settings_a = internal_library_settings(corrupt_root)
        settings_b = internal_library_settings(corrupt_root)
        assert settings_a["library_id"] == settings_b["library_id"], \
            "corrupt marker should produce stable library_id across calls"
        marker_after = json.loads((corrupt_root / MARKER_NAME).read_text())
        assert marker_after["library_id"] == settings_a["library_id"], \
            "generated library_id should be written back to marker"

        many_files_dir = root / "many-files"
        many_files_dir.mkdir()
        for i in range(100):
            (many_files_dir / f"file{i}.rom").write_bytes(b"x")
        detected = detect_legacy_rom_content(many_files_dir, max_files=50)
        assert detected is not None
        assert detected["file_count"] == 50
        assert detected.get("truncated") is True
        detected_full = detect_legacy_rom_content(many_files_dir, max_files=200)
        assert detected_full["file_count"] == 100
        assert "truncated" not in detected_full
    print("gamebox_library self-test OK")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        self_test()
    else:
        print("usage: gamebox_library.py --self-test", file=sys.stderr)
        sys.exit(2)
