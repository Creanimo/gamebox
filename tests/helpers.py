import importlib.machinery
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, relative_path):
    path = ROOT / relative_path
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_couchpotato():
    return load_module("couchpotato_setup", "files/system/usr/libexec/couchpotato-setup")


def load_rom_scan():
    return load_module("gamebox_rom_scan", "files/system/usr/libexec/gamebox-rom-scan.py")


def load_theme():
    return load_module("couchpotato_theme", "files/system/usr/share/couchpotato-setup/couchpotato_theme.py")


def write_script(path, content="#!/bin/sh\nexit 0\n", executable=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    if executable:
        path.chmod(0o755)
    return path
