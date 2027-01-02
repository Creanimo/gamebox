#!/usr/bin/env python3
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import gamebox_library

EXCLUDED_TOP_LEVEL = ("Steam", gamebox_library.MARKER_NAME)
PROGRESS_INTERVAL = 25


class MigrationError(RuntimeError):
    pass


@dataclass
class CopyResult:
    copied_files: int = 0
    copied_bytes: int = 0
    skipped_symlinks: list = field(default_factory=list)
    verified: bool = False


def iter_library_files(root):
    root = Path(root)
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0] in EXCLUDED_TOP_LEVEL:
            continue
        yield path, rel


def library_usage_bytes(root):
    total = 0
    for path, _rel in iter_library_files(root):
        if path.is_file() or path.is_symlink():
            total += path.lstat().st_size
    return total


def library_status(config=None, environ=None):
    environ = os.environ if environ is None else environ
    desired_root = None
    try:
        configured = gamebox_library.library_from_settings(
            config if config is not None else gamebox_library.load_settings()
        )
        if configured:
            desired_root = str(configured.root)
    except gamebox_library.LibraryUnavailable:
        desired_root = None
    try:
        library = gamebox_library.resolve_library(settings=config, environ=environ, provision_internal=False)
        gamebox_library.validate_library(library)
        return {
            "ok": True,
            "mode": "library" if library.requires_marker else "legacy",
            "root": str(library.root),
            "rom_root": str(library.rom_root),
            "library_id": library.library_id,
            "device_uuid": library.device_uuid,
            "used_bytes": library_usage_bytes(library.root),
            "free_bytes": shutil.disk_usage(library.root).free,
            "error": None,
        }
    except gamebox_library.LibraryUnavailable as exc:
        return {
            "ok": False,
            "mode": "library" if desired_root else ("legacy" if config and config.get("rom_root") else "none"),
            "root": desired_root or (config.get("rom_root") if config else None),
            "rom_root": None,
            "library_id": None,
            "device_uuid": None,
            "used_bytes": 0,
            "free_bytes": 0,
            "error": str(exc),
        }


def plan_migration(src_root, dst_root):
    src_root = Path(src_root)
    dst_root = Path(dst_root)
    if not src_root.is_dir():
        raise MigrationError(f"source library is not an available directory: {src_root}")
    if not dst_root.is_dir():
        raise MigrationError(f"destination library is not an available directory: {dst_root}")
    src_resolved = src_root.resolve()
    dst_resolved = dst_root.resolve()
    if dst_resolved == src_resolved or dst_resolved in src_resolved.parents or src_resolved in dst_resolved.parents:
        raise MigrationError(f"source and destination must not contain one another: {src_root} vs {dst_root}")
    used = library_usage_bytes(src_root)
    free = shutil.disk_usage(dst_root).free
    if used > free:
        raise MigrationError(
            f"not enough free space on {dst_root}: need {used} bytes, have {free} bytes"
        )
    return {"used_bytes": used, "free_bytes": free}


def copy_library(src_root, dst_root, progress=None):
    result = CopyResult()
    for path, rel in iter_library_files(src_root):
        target = Path(dst_root) / rel
        if path.is_symlink():
            result.skipped_symlinks.append(str(rel))
            continue
        if not path.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        size = path.lstat().st_size
        if target.lstat().st_size != size:
            raise MigrationError(f"size mismatch after copy: {rel}")
        result.copied_files += 1
        result.copied_bytes += size
        if progress and result.copied_files % PROGRESS_INTERVAL == 0:
            progress(result.copied_files, result.copied_bytes, str(rel))
    if progress:
        progress(result.copied_files, result.copied_bytes, "")
    return result


def verify_copy(src_root, dst_root):
    mismatches = []
    for path, rel in iter_library_files(src_root):
        if path.is_symlink() or not path.is_file():
            continue
        target = Path(dst_root) / rel
        if not target.is_file() or target.lstat().st_size != path.lstat().st_size:
            mismatches.append(str(rel))
    return mismatches


def migrate_library(src_root, dst_root, progress=None):
    plan_migration(src_root, dst_root)
    result = copy_library(src_root, dst_root, progress)
    mismatches = verify_copy(src_root, dst_root)
    if mismatches:
        raise MigrationError(
            f"verification failed for {len(mismatches)} file(s), first: {mismatches[0]}"
        )
    result.verified = True
    return result


def cleanup_source(src_root, dst_root):
    removed = 0
    for path, rel in iter_library_files(src_root):
        if path.is_symlink() or not path.is_file():
            continue
        target = Path(dst_root) / rel
        if target.is_file() and target.lstat().st_size == path.lstat().st_size:
            path.unlink()
            removed += 1
    src = Path(src_root)
    for directory in sorted((p for p in src.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            directory.rmdir()
        except OSError:
            pass
    return removed


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "src-library"
        gamebox_library.provision_library(src, "src-id")
        (src / "ROMs" / "gba" / "game.gba").write_bytes(b"rom-data")
        (src / "Movies" / "film.mkv").write_bytes(b"movie-data" * 100)
        (src / "Steam" / "steamapps").mkdir(parents=True)
        (src / "Steam" / "steamapps" / "app.vdf").write_bytes(b"steam")
        dst = root / "dst-library"
        gamebox_library.provision_library(dst, "dst-id")

        plan = plan_migration(src, dst)
        assert plan["used_bytes"] > 0
        assert plan["free_bytes"] >= plan["used_bytes"]

        nested = src / "nested"
        nested.mkdir()
        try:
            plan_migration(src, nested)
            raise AssertionError("expected MigrationError for destination inside source")
        except MigrationError as exc:
            assert "must not contain one another" in str(exc)
        try:
            plan_migration(nested, src)
            raise AssertionError("expected MigrationError for source inside destination")
        except MigrationError as exc:
            assert "must not contain one another" in str(exc)
        nested.rmdir()

        events = []
        result = migrate_library(src, dst, progress=lambda f, b, rel: events.append((f, rel)))
        assert result.verified
        assert result.copied_files == 2, f"Steam dir and marker must be excluded, got {result.copied_files}"
        assert (dst / "ROMs" / "gba" / "game.gba").read_bytes() == b"rom-data"
        assert not (dst / "Steam" / "steamapps" / "app.vdf").exists(), "Steam content must not be copied"
        import json
        marker = json.loads((dst / gamebox_library.MARKER_NAME).read_text())
        assert marker["library_id"] == "dst-id", "destination marker must not be overwritten by source marker"
        assert events, "progress callback should have fired"
        assert (src / "ROMs" / "gba" / "game.gba").exists(), "source must be kept after migration"

        mismatches = verify_copy(src, dst)
        assert mismatches == []
        (dst / "Movies" / "film.mkv").write_bytes(b"corrupted")
        assert verify_copy(src, dst) == ["Movies/film.mkv"]
        (dst / "Movies" / "film.mkv").write_bytes(b"movie-data" * 100)

        mod = sys.modules[__name__]
        real_copy = mod.copy_library
        def partial_copy(src_root, dst_root, progress=None):
            result = real_copy(src_root, dst_root, progress)
            (Path(dst_root) / "Movies" / "film.mkv").unlink()
            result.copied_files -= 1
            return result
        mod.copy_library = partial_copy
        try:
            migrate_library(src, dst)
            raise AssertionError("expected MigrationError for failed verification")
        except MigrationError as exc:
            assert "verification failed" in str(exc)
        finally:
            mod.copy_library = real_copy
        (dst / "Movies" / "film.mkv").write_bytes(b"movie-data" * 100)

        status = library_status(config={"config_version": 1, "library_root": str(src), "library_id": "src-id"}, environ={})
        assert status["ok"] is True
        assert status["mode"] == "library"
        assert status["used_bytes"] > 0
        missing = library_status(config={"config_version": 1, "library_root": str(root / "gone"), "library_id": "x"}, environ={})
        assert missing["ok"] is False
        assert missing["root"] == str(root / "gone"), "desired root should still be reported when unavailable"
        assert missing["error"]

        original_disk_usage = shutil.disk_usage
        class TinyUsage:
            def __init__(self, free): self.free = free
        shutil.disk_usage = lambda path: TinyUsage(1)
        try:
            plan_migration(src, dst)
            raise AssertionError("expected MigrationError for insufficient space")
        except MigrationError as exc:
            assert "not enough free space" in str(exc)
        finally:
            shutil.disk_usage = original_disk_usage

        removed = cleanup_source(src, dst)
        assert removed == 2
        assert not (src / "ROMs" / "gba" / "game.gba").exists()
        assert (src / gamebox_library.MARKER_NAME).exists(), "source marker should survive cleanup"
    print("gamebox_migrate self-test OK")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        self_test()
    else:
        print("usage: gamebox_migrate.py --self-test", file=sys.stderr)
        sys.exit(2)
