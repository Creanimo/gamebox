#!/usr/bin/env python3
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

MIN_LIBRARY_DISK_BYTES = 8 * 1024 * 1024 * 1024
SYSTEM_MOUNT_PREFIXES = ("/", "/boot", "/var", "/etc", "/usr", "/home", "/var/home", "/opt", "/srv", "/root")
INSTALLER_TRANSPORTS = ("usb", "mmc")
USER_MOUNT_PREFIXES = ("/mnt/", "/media/", "/run/media/", "/var/mnt/")


class StorageError(RuntimeError):
    pass


def default_runner(cmd, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, check=False, **kwargs)


@dataclass(frozen=True)
class Partition:
    path: str
    name: str
    size_bytes: int = 0
    filesystem: str | None = None
    uuid: str | None = None
    mountpoint: str | None = None
    label: str | None = None


@dataclass(frozen=True)
class Disk:
    path: str
    name: str
    size_bytes: int
    model: str = ""
    transport: str = ""
    removable: bool = False
    readonly: bool = False
    partitions: tuple = field(default_factory=tuple)

    @property
    def display_name(self):
        parts = [self.model.strip()] if self.model.strip() else []
        parts.append(format_size(self.size_bytes))
        parts.append(self.path)
        return " ".join(parts)


@dataclass(frozen=True)
class MountedFilesystem:
    source: str
    target: str
    filesystem: str
    size_bytes: int = 0
    available_bytes: int = 0

    @property
    def display_name(self):
        parts = [self.target]
        if self.filesystem:
            parts.append(f"({self.filesystem})")
        if self.size_bytes:
            parts.append(format_size(self.size_bytes))
        if self.available_bytes:
            parts.append(f"{format_size(self.available_bytes)} free")
        return " ".join(parts)


def format_size(size_bytes):
    value = float(size_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} PiB"


def parse_lsblk_json(output):
    try:
        data = json.loads(output)
    except json.JSONDecodeError as exc:
        raise StorageError(f"could not parse lsblk output: {exc}") from exc
    devices = data.get("blockdevices", []) if isinstance(data, dict) else []
    if not isinstance(devices, list):
        raise StorageError("lsblk output missing blockdevices list")
    return devices


def _int(value):
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            return int(text)
    return 0


def _bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return False


def _str(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def parse_partition(raw):
    return Partition(
        path=raw.get("path") or f"/dev/{raw.get('name', '')}",
        name=raw.get("name", ""),
        size_bytes=_int(raw.get("size")),
        filesystem=_str(raw.get("fstype")),
        uuid=_str(raw.get("uuid")),
        mountpoint=_str(raw.get("mountpoint")),
        label=_str(raw.get("label")),
    )


def parse_disk(raw):
    children = raw.get("children") or []
    partitions = tuple(parse_partition(child) for child in children if isinstance(child, dict))
    return Disk(
        path=raw.get("path") or f"/dev/{raw.get('name', '')}",
        name=raw.get("name", ""),
        size_bytes=_int(raw.get("size")),
        model=raw.get("model") or "",
        transport=raw.get("tran") or "",
        removable=_bool(raw.get("rm")),
        readonly=_bool(raw.get("ro")),
        partitions=partitions,
    )


def list_disks(runner=None):
    runner = runner or default_runner
    result = runner([
        "lsblk", "--json", "--bytes", "--output",
        "NAME,PATH,SIZE,TYPE,FSTYPE,UUID,MOUNTPOINT,LABEL,MODEL,TRAN,RM,RO",
    ])
    if result.returncode != 0:
        detail = result.stderr.strip() or "lsblk failed"
        raise StorageError(f"could not list block devices: {detail}")
    disks = []
    for raw in parse_lsblk_json(result.stdout):
        if not isinstance(raw, dict):
            continue
        if raw.get("type") != "disk":
            continue
        disks.append(parse_disk(raw))
    return disks


def is_system_disk(disk):
    for partition in disk.partitions:
        mountpoint = partition.mountpoint
        if not mountpoint:
            continue
        for prefix in SYSTEM_MOUNT_PREFIXES:
            if mountpoint == prefix:
                return True
            if prefix != "/" and mountpoint.startswith(prefix + "/"):
                return True
    return False


def is_installer_disk(disk):
    if disk.transport.lower() in INSTALLER_TRANSPORTS and disk.removable:
        return True
    for partition in disk.partitions:
        label = (partition.label or "").lower()
        if any(token in label for token in ("installer", "live", "anaconda", "iso9660")):
            return True
        if partition.filesystem and partition.filesystem.lower() == "iso9660":
            return True
    return False


def disk_eligibility(disk):
    if disk.readonly:
        return "read-only"
    if disk.size_bytes < MIN_LIBRARY_DISK_BYTES:
        return f"smaller than {format_size(MIN_LIBRARY_DISK_BYTES)}"
    if is_system_disk(disk):
        return "system disk"
    if disk.removable:
        return "removable disk"
    if is_installer_disk(disk):
        return "installer media"
    return None


def find_eligible_disks(disks):
    return [disk for disk in disks if disk_eligibility(disk) is None]


def is_user_mount_target(target):
    if not target:
        return False
    for prefix in USER_MOUNT_PREFIXES:
        if target.startswith(prefix):
            return True
    return False


def is_system_mount_target(target):
    if not target:
        return False
    if is_user_mount_target(target):
        return False
    for prefix in SYSTEM_MOUNT_PREFIXES:
        if target == prefix:
            return True
        if prefix != "/" and target.startswith(prefix + "/"):
            return True
    return False


def parse_findmnt_json(output):
    try:
        data = json.loads(output)
    except json.JSONDecodeError as exc:
        raise StorageError(f"could not parse findmnt output: {exc}") from exc
    filesystems = data.get("filesystems", []) if isinstance(data, dict) else []
    if not isinstance(filesystems, list):
        raise StorageError("findmnt output missing filesystems list")
    return filesystems


def find_mounted_filesystems(runner=None, min_size_bytes=MIN_LIBRARY_DISK_BYTES):
    runner = runner or default_runner
    result = runner([
        "findmnt", "--json", "--bytes", "--output",
        "SOURCE,TARGET,FSTYPE,SIZE,AVAIL",
    ])
    if result.returncode != 0:
        detail = result.stderr.strip() or "findmnt failed"
        raise StorageError(f"could not list mounted filesystems: {detail}")
    candidates = []
    for raw in parse_findmnt_json(result.stdout):
        if not isinstance(raw, dict):
            continue
        target = _str(raw.get("target"))
        source = _str(raw.get("source"))
        fstype = _str(raw.get("fstype"))
        if not target or not source:
            continue
        if not is_user_mount_target(target):
            continue
        if is_system_mount_target(target):
            continue
        if source in ("tmpfs", "devtmpfs", "overlay", "proc", "sysfs", "cgroup", "devpts", "mqueue", "securityfs", "debugfs", "tracefs", "configfs", "fusectl", "hugetlbfs", "pstore", "bpf", "binfmt_misc", "autofs", "efivarfs"):
            continue
        if fstype and fstype.lower() in ("iso9660", "squashfs"):
            continue
        size_bytes = _int(raw.get("size"))
        if size_bytes > 0 and size_bytes < min_size_bytes:
            continue
        candidates.append(MountedFilesystem(
            source=source,
            target=target,
            filesystem=fstype or "unknown",
            size_bytes=size_bytes,
            available_bytes=_int(raw.get("avail")),
        ))
    return candidates


def get_mount_uuid(target, runner=None):
    runner = runner or default_runner
    result = runner(["findmnt", "-no", "UUID", "--target", str(target)])
    if result.returncode != 0:
        return None
    uuid = result.stdout.strip()
    return uuid or None


def self_test():
    import tempfile

    def expect_error(error_type, callback):
        try:
            callback()
        except error_type:
            return
        raise AssertionError(f"expected {error_type.__name__}")

    sample_lsblk = json.dumps({
        "blockdevices": [
            {
                "name": "nvme0n1", "path": "/dev/nvme0n1", "size": 512110190592,
                "type": "disk", "model": "Samsung SSD 980", "tran": "nvme", "rm": False, "ro": False,
                "children": [
                    {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "size": 629145600,
                     "fstype": "vfat", "uuid": "ABCD-1234", "mountpoint": "/boot/efi"},
                    {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "size": 509333336064,
                     "fstype": "btrfs", "uuid": "root-uuid", "mountpoint": "/"},
                ],
            },
            {
                "name": "sda", "path": "/dev/sda", "size": 2000398934016,
                "type": "disk", "model": "WDC WD20EZRX", "tran": "sata", "rm": False, "ro": False,
                "children": [
                    {"name": "sda1", "path": "/dev/sda1", "size": 2000398934016,
                     "fstype": "ext4", "uuid": "hdd-uuid-1234", "mountpoint": "/mnt/my-hdd"},
                ],
            },
            {
                "name": "sdc", "path": "/dev/sdc", "size": 32017047552,
                "type": "disk", "model": "USB Flash", "tran": "usb", "rm": True, "ro": False,
                "children": [
                    {"name": "sdc1", "path": "/dev/sdc1", "size": 32017047552,
                     "fstype": "iso9660", "uuid": "iso-uuid", "mountpoint": None, "label": "Fedora-Live"},
                ],
            },
        ]
    })

    sample_findmnt = json.dumps({
        "filesystems": [
            {"source": "/dev/nvme0n1p3", "target": "/", "fstype": "btrfs",
             "size": 509333336064, "avail": 200000000000},
            {"source": "/dev/nvme0n1p1", "target": "/boot/efi", "fstype": "vfat",
             "size": 629145600, "avail": 600000000},
            {"source": "/dev/sda1", "target": "/mnt/my-hdd", "fstype": "ext4",
             "size": 2000398934016, "avail": 1500000000000},
            {"source": "/dev/sdb1", "target": "/run/media/gamebox/USB-Drive", "fstype": "ntfs",
             "size": 1000204886016, "avail": 800000000000},
            {"source": "tmpfs", "target": "/tmp", "fstype": "tmpfs",
             "size": 8589934592, "avail": 8589934592},
            {"source": "/dev/sdc1", "target": "/run/media/gamebox/Fedora-Live", "fstype": "iso9660",
             "size": 2147483648, "avail": 0},
            {"source": "/dev/sdd1", "target": "/mnt/tiny", "fstype": "ext4",
             "size": 1073741824, "avail": 1000000000},
            {"source": "/dev/sde1", "target": "/var/mnt/gamebox", "fstype": "ext4",
             "size": 4000787030016, "avail": 3000000000000},
        ]
    })

    class MockResult:
        def __init__(self, returncode=0, stdout="", stderr=""):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def mock_runner(cmd, **kwargs):
        cmd_str = " ".join(str(c) for c in cmd)
        if "lsblk" in cmd_str:
            return MockResult(0, sample_lsblk)
        if "findmnt" in cmd_str and "--json" in cmd_str:
            return MockResult(0, sample_findmnt)
        if "findmnt" in cmd_str and "UUID" in cmd_str:
            return MockResult(0, "hdd-uuid-1234\n")
        return MockResult(0)

    disks = list_disks(runner=mock_runner)
    assert len(disks) == 3, f"expected 3 disks, got {len(disks)}"

    nvme = disks[0]
    assert is_system_disk(nvme), "nvme with / should be system disk"
    assert disk_eligibility(nvme) == "system disk"

    sda = disks[1]
    assert not is_system_disk(sda)
    assert disk_eligibility(sda) is None

    sdc = disks[2]
    assert sdc.removable
    assert disk_eligibility(sdc) == "removable disk"
    assert is_installer_disk(sdc)

    eligible = find_eligible_disks(disks)
    assert [d.name for d in eligible] == ["sda"]

    assert format_size(0) == "0 B"
    assert format_size(512) == "512 B"
    assert format_size(1024) == "1.0 KiB"
    assert format_size(2000398934016) == "1.8 TiB"

    assert is_user_mount_target("/mnt/my-hdd")
    assert is_user_mount_target("/media/usb")
    assert is_user_mount_target("/run/media/gamebox/USB")
    assert is_user_mount_target("/var/mnt/gamebox/abc")
    assert not is_user_mount_target("/")
    assert not is_user_mount_target("/home/gamebox")
    assert not is_user_mount_target("/boot")
    assert not is_user_mount_target("/mnt")

    assert is_system_mount_target("/")
    assert is_system_mount_target("/boot")
    assert is_system_mount_target("/boot/efi")
    assert is_system_mount_target("/var")
    assert is_system_mount_target("/var/home")
    assert is_system_mount_target("/home/gamebox")
    assert not is_system_mount_target("/mnt/my-hdd")
    assert not is_system_mount_target("/media/usb")
    assert not is_system_mount_target("/var/mnt/gamebox"), "user mount prefix must win over /var"
    assert not is_system_mount_target("/var/mnt/gamebox/library")

    mounted = find_mounted_filesystems(runner=mock_runner)
    targets = [m.target for m in mounted]
    assert "/mnt/my-hdd" in targets, f"/mnt/my-hdd should be a candidate, got: {targets}"
    assert "/run/media/gamebox/USB-Drive" in targets, "USB drive should be a candidate"
    assert "/" not in targets, "root should be excluded"
    assert "/boot/efi" not in targets, "EFI should be excluded"
    assert "/tmp" not in targets, "tmpfs should be excluded"
    assert "/run/media/gamebox/Fedora-Live" not in targets, "ISO should be excluded"
    assert "/mnt/tiny" not in targets, "tiny filesystem should be excluded"
    assert "/var/mnt/gamebox" in targets, "/var/mnt user mount should be a candidate"

    hdd = next(m for m in mounted if m.target == "/mnt/my-hdd")
    assert hdd.source == "/dev/sda1"
    assert hdd.filesystem == "ext4"
    assert hdd.size_bytes == 2000398934016
    assert hdd.available_bytes == 1500000000000
    assert "/mnt/my-hdd" in hdd.display_name
    assert "ext4" in hdd.display_name

    uuid = get_mount_uuid("/mnt/my-hdd", runner=mock_runner)
    assert uuid == "hdd-uuid-1234"

    def failing_runner(cmd, **kwargs):
        return MockResult(1, "", "mock failure")

    expect_error(StorageError, lambda: list_disks(runner=failing_runner))
    expect_error(StorageError, lambda: find_mounted_filesystems(runner=failing_runner))

    bad_json_runner = lambda cmd, **kwargs: MockResult(0, "not json")
    expect_error(StorageError, lambda: list_disks(runner=bad_json_runner))
    expect_error(StorageError, lambda: find_mounted_filesystems(runner=bad_json_runner))

    empty_findmnt = json.dumps({"filesystems": []})
    empty_runner = lambda cmd, **kwargs: MockResult(0, empty_findmnt)
    assert find_mounted_filesystems(runner=empty_runner) == []

    print("gamebox_storage self-test OK")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        self_test()
    else:
        print("usage: gamebox_storage.py --self-test", file=sys.stderr)
        sys.exit(2)
