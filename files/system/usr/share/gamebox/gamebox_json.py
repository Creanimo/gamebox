import json
import os
from pathlib import Path


def layered_candidates(env_var, etc_path, share_path, fallback_path=None):
    candidates = []
    if os.environ.get(env_var):
        candidates.append(Path(os.environ[env_var]))
    candidates.append(Path(etc_path))
    if fallback_path is not None:
        candidates.append(Path(fallback_path))
    candidates.append(Path(share_path))
    return candidates


def load_first_json(candidates, default=None, required=False):
    for candidate in candidates:
        if candidate.exists():
            return json.loads(candidate.read_text())
    if required:
        raise FileNotFoundError(f"none of the JSON candidates exist: {candidates}")
    return default


def atomic_write_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
