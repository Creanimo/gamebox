#!/usr/bin/env python3
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

DEFAULT_MANIFEST_URL = "https://raw.githubusercontent.com/Creanimo/gamebox/main/files/system/usr/share/gamebox/cores-manifest.json"
DEFAULT_UPDATE_INTERVAL = 7 * 24 * 3600
RETRY_INTERVAL = 3600
BACKUP_SUFFIX = ".gamebox-bak"


def emit(event, message):
    print(json.dumps({"event": event, "message": message}), flush=True)


def core_source():
    return Path(os.environ.get("GAMEBOX_CORE_SOURCE", "/usr/share/gamebox/retroarch/cores"))


def core_target():
    if os.environ.get("GAMEBOX_CORE_TARGET"):
        return Path(os.environ["GAMEBOX_CORE_TARGET"])
    return Path.home() / ".var/app/org.libretro.RetroArch/config/retroarch/cores"


def manifest_path():
    return Path(os.environ.get("GAMEBOX_CORE_MANIFEST", "/usr/share/gamebox/cores-manifest.json"))


def state_path():
    if os.environ.get("GAMEBOX_CORE_STATE"):
        return Path(os.environ["GAMEBOX_CORE_STATE"])
    return Path.home() / ".config/gamebox/cores-state.json"


def manifest_url():
    return os.environ.get("GAMEBOX_CORE_MANIFEST_URL", DEFAULT_MANIFEST_URL)


def load_manifest(path):
    data = json.loads(path.read_text())
    cores = data.get("cores")
    if not isinstance(cores, list):
        raise ValueError(f"{path} has no cores list")
    return cores


def load_state():
    path = state_path()
    if path.exists():
        try:
            state = json.loads(path.read_text())
            if isinstance(state, dict):
                return state
        except json.JSONDecodeError:
            pass
    return {}


def save_state(state):
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    tmp.replace(path)


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def install_bytes(data, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = target.with_name(target.name + BACKUP_SUFFIX)
    if target.exists():
        shutil.copyfile(target, backup)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def fetch_bytes(url, timeout=30):
    request = urllib.request.Request(url, headers={"User-Agent": "gamebox-core-manager"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def on_metered_connection():
    try:
        result = subprocess.run(
            [
                "busctl", "get-property", "org.freedesktop.NetworkManager",
                "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager", "Metered",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode != 0:
        return False
    parts = result.stdout.strip().split()
    return bool(parts) and parts[-1] in {"1", "3"}


def sync_image():
    source = core_source()
    if not source.is_dir():
        emit("failure", f"Baked cores missing at {source}")
        return 1
    try:
        cores = load_manifest(manifest_path())
    except (OSError, ValueError) as exc:
        emit("failure", f"Cannot read core manifest: {exc}")
        return 1
    target = core_target()
    state = load_state()
    changed = False
    for entry in cores:
        name = entry["file"]
        image_core = source / name
        user_core = target / name
        if not image_core.is_file():
            emit("progress", f"Image core {name} missing; skipping")
            continue
        image_hash = sha256_file(image_core)
        if user_core.exists() and sha256_file(user_core) == image_hash:
            continue
        user_version = state.get(name, {}).get("version", "")
        if user_core.exists() and user_version > entry["version"]:
            emit("progress", f"Keeping newer user core {name} ({user_version} > image {entry['version']})")
            continue
        emit("progress", f"Installing {name} (image version {entry['version']})")
        install_bytes(image_core.read_bytes(), user_core)
        state[name] = {"version": entry["version"], "sha256": image_hash}
        changed = True
    if changed:
        save_state(state)
    emit("success", "Cores synced")
    return 0


def check_update(force=False):
    state = load_state()
    now = time.time()
    interval = int(os.environ.get("GAMEBOX_CORE_UPDATE_INTERVAL", DEFAULT_UPDATE_INTERVAL))
    if not force:
        if now - state.get("last-attempt", 0) < RETRY_INTERVAL:
            emit("progress", "Core update checked recently; skipping")
            return 0
        if now - state.get("last-success", 0) < interval:
            emit("progress", "Cores checked recently; skipping")
            return 0
    if on_metered_connection():
        emit("progress", "Metered connection; skipping core update check")
        return 0
    state["last-attempt"] = now
    try:
        remote = json.loads(fetch_bytes(manifest_url()).decode("utf-8"))
        remote_cores = remote.get("cores")
        if not isinstance(remote_cores, list):
            raise ValueError("remote manifest has no cores list")
    except Exception as exc:
        emit("progress", f"Could not check for core updates: {exc}")
        save_state(state)
        return 0
    state["last-success"] = now
    target = core_target()
    for entry in remote_cores:
        name = entry.get("file")
        version = entry.get("version", "")
        url = entry.get("url")
        expected = entry.get("sha256", "")
        if not name or not url:
            continue
        user_core = target / name
        current_version = state.get(name, {}).get("version", "")
        if user_core.exists() and sha256_file(user_core) == expected:
            if current_version != version:
                state[name] = {"version": version, "sha256": expected}
            continue
        if version < current_version:
            continue
        emit("progress", f"Downloading {name} {version}")
        try:
            data = fetch_bytes(url)
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected:
                raise ValueError(f"checksum mismatch (expected {expected}, got {actual})")
            install_bytes(data, user_core)
        except Exception as exc:
            emit("progress", f"Keeping existing {name}: {exc}")
            continue
        state[name] = {"version": version, "sha256": expected}
        emit("progress", f"Updated {name} to {version}")
    save_state(state)
    emit("success", "Core update check finished")
    return 0


def self_test():
    global on_metered_connection
    on_metered_connection = lambda: False
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "image-cores"
        target = root / "user-cores"
        remote_dir = root / "remote"
        manifest = root / "manifest.json"
        remote_manifest = root / "remote-manifest.json"
        source.mkdir()
        os.environ["GAMEBOX_CORE_SOURCE"] = str(source)
        os.environ["GAMEBOX_CORE_TARGET"] = str(target)
        os.environ["GAMEBOX_CORE_STATE"] = str(root / "state.json")
        os.environ["GAMEBOX_CORE_MANIFEST"] = str(manifest)
        os.environ["GAMEBOX_CORE_MANIFEST_URL"] = remote_manifest.as_uri()
        os.environ["GAMEBOX_CORE_UPDATE_INTERVAL"] = "604800"

        def write_core(directory, name, data):
            directory.mkdir(parents=True, exist_ok=True)
            (directory / name).write_bytes(data)

        def entry(name, version, data, url):
            return {
                "file": name,
                "version": version,
                "sha256": hashlib.sha256(data).hexdigest(),
                "url": url,
            }

        def write_manifest(path, entries):
            path.write_text(json.dumps({"cores": entries}))

        write_core(source, "a.so", b"image-a-1")
        write_manifest(manifest, [entry("a.so", "2027-01-01", b"image-a-1", "")])
        assert sync_image() == 0
        assert (target / "a.so").read_bytes() == b"image-a-1"
        assert load_state()["a.so"]["version"] == "2027-01-01"

        write_core(target, "a.so", b"old-user-a")
        write_core(source, "a.so", b"image-a-2")
        write_manifest(manifest, [entry("a.so", "2027-01-02", b"image-a-2", "")])
        assert sync_image() == 0
        assert (target / "a.so").read_bytes() == b"image-a-2"
        assert (target / ("a.so" + BACKUP_SUFFIX)).read_bytes() == b"old-user-a"

        state = load_state()
        state["a.so"]["version"] = "2027-01-09"
        save_state(state)
        write_core(target, "a.so", b"newer-user-a")
        write_core(source, "a.so", b"image-a-3")
        write_manifest(manifest, [entry("a.so", "2027-01-03", b"image-a-3", "")])
        assert sync_image() == 0
        assert (target / "a.so").read_bytes() == b"newer-user-a"

        write_core(remote_dir, "a.so", b"remote-a-4")
        write_manifest(remote_manifest, [entry("a.so", "2027-01-04", b"remote-a-4", (remote_dir / "a.so").as_uri())])
        state = load_state()
        state["a.so"]["version"] = "2027-01-01"
        save_state(state)
        write_core(target, "a.so", b"image-a-2")
        assert check_update(force=True) == 0
        assert (target / "a.so").read_bytes() == b"remote-a-4"
        assert load_state()["a.so"]["version"] == "2027-01-04"

        write_core(remote_dir, "a.so", b"remote-a-5")
        write_manifest(remote_manifest, [entry("a.so", "2027-01-05", b"remote-a-5", (remote_dir / "a.so").as_uri())])
        assert check_update() == 0
        assert (target / "a.so").read_bytes() == b"remote-a-4"

        os.environ["GAMEBOX_CORE_MANIFEST_URL"] = (root / "missing.json").as_uri()
        assert check_update(force=True) == 0
        assert (target / "a.so").read_bytes() == b"remote-a-4"

        os.environ["GAMEBOX_CORE_MANIFEST_URL"] = remote_manifest.as_uri()
        write_manifest(remote_manifest, [entry("a.so", "2027-01-06", b"remote-a-6", (remote_dir / "a.so").as_uri())])
        assert check_update(force=True) == 0
        assert (target / "a.so").read_bytes() == b"remote-a-4"
        assert load_state()["a.so"]["version"] == "2027-01-04"
    print("gamebox-core-manager self-test OK")


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    if command == "sync-image":
        return sync_image()
    if command == "check-update":
        return check_update(force="--now" in argv[2:])
    print("usage: gamebox-core-manager.py {sync-image|check-update [--now]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--self-test":
        self_test()
    else:
        sys.exit(main(sys.argv))
