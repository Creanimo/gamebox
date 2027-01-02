#!/usr/bin/env python3
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import gamebox_library

KODI_FLATPAK_ID = "tv.kodi.Kodi"
MEDIA_SOURCES = (
    ("video", "Gamebox Movies", "Movies"),
    ("video", "Gamebox TV", "TV"),
    ("music", "Gamebox Music", "Music"),
)


def kodi_userdata_dir(environ=None):
    environ = os.environ if environ is None else environ
    override = environ.get("GAMEBOX_KODI_USERDATA")
    if override:
        return Path(override)
    home = Path(environ.get("HOME") or Path.home())
    return home / ".var/app" / KODI_FLATPAK_ID / "config" / "Kodi" / "userdata"


def resolve_library(environ):
    return gamebox_library.resolve_library(environ=environ, provision_internal=False)


def source_paths(section):
    paths = []
    for source in section.findall("source"):
        path_el = source.find("path")
        if path_el is not None and path_el.text:
            paths.append(path_el.text.strip())
    return paths


def build_source(name, path):
    source = ET.Element("source")
    name_el = ET.SubElement(source, "name")
    name_el.text = name
    path_el = ET.SubElement(source, "path")
    path_el.text = str(path)
    allow_el = ET.SubElement(source, "allowsharing")
    allow_el.text = "true"
    return source


def ensure_sources(userdata_dir, library_root):
    userdata_dir = Path(userdata_dir)
    sources_path = userdata_dir / "sources.xml"
    if sources_path.exists():
        try:
            tree = ET.parse(sources_path)
            root = tree.getroot()
        except (OSError, ET.ParseError) as exc:
            raise gamebox_library.LibraryUnavailable(f"could not parse {sources_path}: {exc}") from exc
    else:
        root = ET.Element("sources")
        tree = ET.ElementTree(root)
    changed = False
    added = []
    for kind, name, subdir in MEDIA_SOURCES:
        path = Path(library_root) / subdir
        section = root.find(kind)
        if section is None:
            section = ET.SubElement(root, kind)
        if str(path) in source_paths(section):
            continue
        section.append(build_source(name, path))
        added.append(name)
        changed = True
    if not changed:
        return []
    if hasattr(ET, "indent"):
        ET.indent(tree, space="  ")
    userdata_dir.mkdir(parents=True, exist_ok=True)
    tmp = sources_path.with_name(sources_path.name + f".{os.getpid()}.tmp")
    try:
        data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(sources_path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return added


def main():
    environ = os.environ
    try:
        library = resolve_library(environ)
        gamebox_library.validate_library(library)
    except gamebox_library.LibraryUnavailable as exc:
        print(f"gamebox-kodi-sources: library unavailable: {exc}; Kodi sources unchanged", file=sys.stderr)
        return 1
    for _, _, subdir in MEDIA_SOURCES:
        media_dir = library.root / subdir
        try:
            media_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(f"gamebox-kodi-sources: could not create {media_dir}: {exc}", file=sys.stderr)
            return 1
    try:
        added = ensure_sources(kodi_userdata_dir(environ), library.root)
    except gamebox_library.LibraryUnavailable as exc:
        print(f"gamebox-kodi-sources: {exc}; Kodi sources unchanged", file=sys.stderr)
        return 1
    if added:
        print(f"gamebox-kodi-sources: added sources: {', '.join(added)}")
    else:
        print("gamebox-kodi-sources: sources already up to date")
    return 0


def self_test():
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for key in (
            "GAMEBOX_LIBRARY_ROOT",
            "GAMEBOX_LIBRARY_ID",
            "GAMEBOX_LIBRARY_DEVICE_UUID",
            "COUCHPOTATO_ROM_ROOT",
            "GAMEBOX_ROM_ROOT",
        ):
            os.environ.pop(key, None)
        os.environ["HOME"] = str(root / "home")
        os.environ["COUCHPOTATO_CONFIG"] = str(root / "no-such-config.json")
        os.environ["GAMEBOX_KODI_USERDATA"] = str(root / "kodi-userdata")

        lib_root = root / "library"
        library = gamebox_library.provision_library(lib_root, "kodi-lib-id")
        os.environ["GAMEBOX_LIBRARY_ROOT"] = str(lib_root)
        os.environ["GAMEBOX_LIBRARY_ID"] = library.library_id

        assert main() == 0
        sources_path = root / "kodi-userdata" / "sources.xml"
        assert sources_path.is_file()
        tree = ET.parse(sources_path)
        root_el = tree.getroot()
        video_paths = source_paths(root_el.find("video"))
        music_paths = source_paths(root_el.find("music"))
        assert str(lib_root / "Movies") in video_paths
        assert str(lib_root / "TV") in video_paths
        assert str(lib_root / "Music") in music_paths

        before = sources_path.read_bytes()
        assert main() == 0, "second run should succeed"
        assert sources_path.read_bytes() == before, "idempotent run rewrote sources.xml"

        tree = ET.parse(sources_path)
        video = tree.getroot().find("video")
        video.append(build_source("My Share", "/media/other/share"))
        tree.write(sources_path, encoding="utf-8", xml_declaration=True)
        assert main() == 0
        tree = ET.parse(sources_path)
        video_paths = source_paths(tree.getroot().find("video"))
        assert "/media/other/share" in video_paths, "custom source was not preserved"
        assert video_paths.count(str(lib_root / "Movies")) == 1, "Gamebox source was duplicated"
        music_paths = source_paths(tree.getroot().find("music"))
        assert str(lib_root / "Music") in music_paths

        protected = sources_path.read_bytes()
        (lib_root / gamebox_library.MARKER_NAME).unlink()
        assert main() == 1, "missing marker should fail closed"
        assert sources_path.read_bytes() == protected, "failed run changed sources.xml"

        os.environ.pop("GAMEBOX_LIBRARY_ROOT", None)
        os.environ.pop("GAMEBOX_LIBRARY_ID", None)
        legacy_roms = root / "legacy" / "ROMs"
        legacy_roms.mkdir(parents=True)
        settings_path = root / "settings.json"
        settings_path.write_text(json.dumps({"rom_root": str(legacy_roms)}))
        os.environ["COUCHPOTATO_CONFIG"] = str(settings_path)
        assert main() == 0, "legacy rom_root should derive media sources from its parent"
        tree = ET.parse(sources_path)
        video_paths = source_paths(tree.getroot().find("video"))
        assert str(legacy_roms.parent / "Movies") in video_paths
        assert (legacy_roms.parent / "Music").is_dir(), "legacy media dirs should be created"

        os.environ["COUCHPOTATO_CONFIG"] = str(root / "missing.json")
        assert main() == 1, "no library and no legacy root should fail closed"
    print("gamebox-kodi-sources self-test OK")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        self_test()
    else:
        sys.exit(main())
