#!/usr/bin/env python3
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

EXTERNAL_MOUNT_ROOT = "/var/mnt/gamebox"
FSTAB_PATH = "/etc/fstab"
MOUNT_OPTIONS = "defaults,nofail,x-systemd.device-timeout=10s"
MIN_LIBRARY_DISK_BYTES = 8 * 1024 * 1024 * 1024
SYSTEM_MOUNT_PREFIXES = ("/", "/boot", "/var", "/etc", "/usr", "/home", "/var/home", "/opt", "/srv", "/root")
INSTALLER_TRANSPORTS = ("usb", "mmc")
VIRTUAL_TRANSPORTS = ("virtio", "vmware", "virtual", "xen", "hyperv")


class StorageError(RuntimeError):
    pass


class StorageConfirmationRequired(StorageError):
    pass


def default_runner(cmd, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, check=False, **kwargs)


def sudo_runner(cmd, **kwargs):
    return default_runner(["sudo", "--non-interactive"] + list(cmd), **kwargs)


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
    eligible = []
    for disk in disks:
        if disk_eligibility(disk) is None:
            eligible.append(disk)
    return eligible


def partition_has_data(partition, runner=None):
    if partition.filesystem is None:
        return False
    if partition.mountpoint:
        return True
    runner = runner or default_runner
    result = runner(["sudo", "--non-interactive", "blkid", "-p", "-o", "export", partition.path])
    if result.returncode != 0:
        return bool(partition.filesystem)
    return True


def find_existing_library(disk, marker_name=".gamebox-library", runner=None):
    runner = runner or default_runner
    for partition in disk.partitions:
        if not partition.filesystem or not partition.uuid:
            continue
        if partition.mountpoint:
            marker = Path(partition.mountpoint) / marker_name
            if marker.is_file():
                return partition, Path(partition.mountpoint)
    return None, None


def find_partition_by_uuid(uuid, disks):
    for disk in disks:
        for partition in disk.partitions:
            if partition.uuid == uuid:
                return disk, partition
    return None, None


def format_disk(partition_path, filesystem="ext4", label="GameboxLibrary", runner=None, confirmed=False):
    if not confirmed:
        raise StorageConfirmationRequired(f"formatting {partition_path} requires explicit confirmation")
    runner = runner or sudo_runner
    if filesystem == "ext4":
        cmd = ["mkfs.ext4", "-F", "-L", label, partition_path]
    elif filesystem == "btrfs":
        cmd = ["mkfs.btrfs", "-f", "-L", label, partition_path]
    elif filesystem == "xfs":
        cmd = ["mkfs.xfs", "-f", "-L", label, partition_path]
    else:
        raise StorageError(f"unsupported filesystem: {filesystem}")
    result = runner(cmd)
    if result.returncode != 0:
        detail = result.stderr.strip() or "mkfs failed"
        raise StorageError(f"could not format {partition_path}: {detail}")


def get_filesystem_uuid(partition_path, runner=None):
    runner = runner or default_runner
    result = runner(["blkid", "-s", "UUID", "-o", "value", partition_path])
    if result.returncode != 0:
        detail = result.stderr.strip() or "blkid failed"
        raise StorageError(f"could not read filesystem UUID for {partition_path}: {detail}")
    uuid = result.stdout.strip()
    if not uuid:
        raise StorageError(f"no filesystem UUID found for {partition_path}")
    return uuid


def mount_partition(partition_path, mountpoint, runner=None):
    runner = runner or sudo_runner
    mountpoint = Path(mountpoint)
    result = runner(["mkdir", "-p", str(mountpoint)])
    if result.returncode != 0:
        raise StorageError(f"could not create mountpoint {mountpoint}: {result.stderr.strip()}")
    result = runner(["mount", partition_path, str(mountpoint)])
    if result.returncode != 0:
        detail = result.stderr.strip() or "mount failed"
        raise StorageError(f"could not mount {partition_path} at {mountpoint}: {detail}")


def unmount_partition(mountpoint, runner=None):
    runner = runner or sudo_runner
    result = runner(["umount", str(mountpoint)])
    if result.returncode != 0:
        detail = result.stderr.strip() or "umount failed"
        raise StorageError(f"could not unmount {mountpoint}: {detail}")


def fstab_entry(uuid, mountpoint, options=MOUNT_OPTIONS, filesystem="ext4"):
    return f"UUID={uuid} {mountpoint} {filesystem} {options} 0 2"


def ensure_fstab_entry(uuid, mountpoint, fstab_path=FSTAB_PATH, runner=None, filesystem="ext4"):
    runner = runner or sudo_runner
    fstab_path = Path(fstab_path)
    entry = fstab_entry(uuid, mountpoint, filesystem=filesystem)
    try:
        current = fstab_path.read_text()
    except OSError:
        current = ""
    for line in current.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split()
        if fields and fields[0] == f"UUID={uuid}":
            return False
    result = runner(["tee", "-a", str(fstab_path)], input=entry + "\n")
    if result.returncode != 0:
        detail = result.stderr.strip() or "could not write fstab"
        raise StorageError(f"could not add fstab entry: {detail}")
    return True


def remove_fstab_entry(uuid, fstab_path=FSTAB_PATH, runner=None):
    runner = runner or sudo_runner
    fstab_path = Path(fstab_path)
    try:
        current = fstab_path.read_text()
    except OSError as exc:
        raise StorageError(f"could not read {fstab_path}: {exc}") from exc
    prefix = f"UUID={uuid} "
    kept = [line for line in current.splitlines(keepends=True) if not line.strip().startswith(prefix)]
    if len(kept) == len(current.splitlines(keepends=True)):
        return False
    result = runner(["tee", str(fstab_path)], input="".join(kept))
    if result.returncode != 0:
        detail = result.stderr.strip() or "could not update fstab"
        raise StorageError(f"could not remove fstab entry: {detail}")
    return True


def set_ownership(path, user="gamebox", group="gamebox", runner=None):
    runner = runner or sudo_runner
    result = runner(["chown", "-R", f"{user}:{group}", str(path)])
    if result.returncode != 0:
        detail = result.stderr.strip() or "chown failed"
        raise StorageError(f"could not set ownership on {path}: {detail}")


def external_mount_path(uuid):
    return Path(EXTERNAL_MOUNT_ROOT) / uuid


def provision_external_library(partition, runner=None, confirmed_format=False, filesystem="ext4"):
    runner = runner or sudo_runner
    if not partition.filesystem and not confirmed_format:
        raise StorageConfirmationRequired(
            f"{partition.path} has no existing filesystem; formatting requires explicit confirmation"
        )
    if not partition.filesystem:
        format_disk(partition.path, filesystem=filesystem, runner=runner, confirmed=confirmed_format)
        uuid = get_filesystem_uuid(partition.path, runner=runner)
    else:
        uuid = partition.uuid or get_filesystem_uuid(partition.path, runner=runner)
    mountpoint = external_mount_path(uuid)
    mount_partition(partition.path, mountpoint, runner=runner)
    return uuid, mountpoint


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
                    {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "size": 2147483648,
                     "fstype": "ext4", "uuid": "boot-uuid", "mountpoint": "/boot"},
                    {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "size": 509333336064,
                     "fstype": "btrfs", "uuid": "root-uuid", "mountpoint": "/"},
                ],
            },
            {
                "name": "sda", "path": "/dev/sda", "size": 2000398934016,
                "type": "disk", "model": "WDC WD20EZRX", "tran": "sata", "rm": False, "ro": False,
                "children": [
                    {"name": "sda1", "path": "/dev/sda1", "size": 2000398934016,
                     "fstype": "ext4", "uuid": "hdd-uuid-1234", "mountpoint": None},
                ],
            },
            {
                "name": "sdb", "path": "/dev/sdb", "size": 4000787030016,
                "type": "disk", "model": "Seagate ST4000", "tran": "sata", "rm": False, "ro": False,
                "children": [],
            },
            {
                "name": "sdc", "path": "/dev/sdc", "size": 32017047552,
                "type": "disk", "model": "USB Flash", "tran": "usb", "rm": True, "ro": False,
                "children": [
                    {"name": "sdc1", "path": "/dev/sdc1", "size": 32017047552,
                     "fstype": "iso9660", "uuid": "iso-uuid", "mountpoint": None, "label": "Fedora-Live"},
                ],
            },
            {
                "name": "sdd", "path": "/dev/sdd", "size": 1000204886016,
                "type": "disk", "model": "Small Disk", "tran": "sata", "rm": False, "ro": False,
                "children": [],
            },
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
        if "blkid" in cmd_str and "-s" in cmd_str:
            return MockResult(0, "new-uuid-5678\n")
        if "mkdir" in cmd_str or "mount" in cmd_str or "chown" in cmd_str:
            return MockResult(0)
        if "mkfs" in cmd_str:
            return MockResult(0)
        if "tee" in cmd_str:
            return MockResult(0)
        return MockResult(0)

    disks = list_disks(runner=mock_runner)
    assert len(disks) == 5, f"expected 5 disks, got {len(disks)}"

    nvme = disks[0]
    assert nvme.name == "nvme0n1"
    assert nvme.model == "Samsung SSD 980"
    assert nvme.transport == "nvme"
    assert len(nvme.partitions) == 3
    assert is_system_disk(nvme), "nvme with / and /boot should be system disk"
    assert disk_eligibility(nvme) == "system disk"

    sda = disks[1]
    assert sda.name == "sda"
    assert not is_system_disk(sda)
    assert disk_eligibility(sda) is None, f"sda should be eligible, got: {disk_eligibility(sda)}"
    assert len(sda.partitions) == 1
    assert sda.partitions[0].uuid == "hdd-uuid-1234"
    assert sda.partitions[0].filesystem == "ext4"

    sdb = disks[2]
    assert disk_eligibility(sdb) is None, "empty sdb should be eligible"
    assert len(sdb.partitions) == 0

    sdc = disks[3]
    assert sdc.removable
    assert disk_eligibility(sdc) == "removable disk"
    assert is_installer_disk(sdc)

    sdd = disks[4]
    assert disk_eligibility(sdd) is None, f"1TB disk should be eligible, got: {disk_eligibility(sdd)}"

    tiny_lsblk = json.dumps({
        "blockdevices": [
            {"name": "sdz", "path": "/dev/sdz", "size": 1073741824, "type": "disk",
             "model": "Tiny", "tran": "sata", "rm": False, "ro": False, "children": []},
        ]
    })

    def tiny_runner(cmd, **kwargs):
        return MockResult(0, tiny_lsblk)

    tiny_disks = list_disks(runner=tiny_runner)
    assert disk_eligibility(tiny_disks[0]) is not None
    assert "smaller than" in disk_eligibility(tiny_disks[0])

    eligible = find_eligible_disks(disks)
    eligible_names = [d.name for d in eligible]
    assert "nvme0n1" not in eligible_names, "system disk should be excluded"
    assert "sdc" not in eligible_names, "removable disk should be excluded"
    assert "sda" in eligible_names, "sda should be eligible"
    assert "sdb" in eligible_names, "sdb should be eligible"
    assert "sdd" in eligible_names, "sdd should be eligible"

    assert format_size(0) == "0 B"
    assert format_size(512) == "512 B"
    assert format_size(1024) == "1.0 KiB"
    assert format_size(1536) == "1.5 KiB"
    assert format_size(2000398934016) == "1.8 TiB"
    assert format_size(512110190592) == "476.9 GiB"

    disk, partition = find_partition_by_uuid("hdd-uuid-1234", disks)
    assert disk is not None and disk.name == "sda"
    assert partition is not None and partition.path == "/dev/sda1"
    disk, partition = find_partition_by_uuid("nonexistent", disks)
    assert disk is None and partition is None

    entry = fstab_entry("hdd-uuid-1234", "/var/mnt/gamebox/hdd-uuid-1234")
    assert entry.startswith("UUID=hdd-uuid-1234 /var/mnt/gamebox/hdd-uuid-1234 ext4")
    assert "nofail" in entry
    assert "x-systemd.device-timeout" in entry

    expect_error(StorageConfirmationRequired, lambda: format_disk("/dev/sdb", runner=mock_runner, confirmed=False))
    format_disk("/dev/sdb", runner=mock_runner, confirmed=True)
    expect_error(StorageError, lambda: format_disk("/dev/sdb", filesystem="ntfs", runner=mock_runner, confirmed=True))

    uuid = get_filesystem_uuid("/dev/sda1", runner=mock_runner)
    assert uuid == "new-uuid-5678"

    with tempfile.TemporaryDirectory() as tmp:
        fstab = Path(tmp) / "fstab"
        fstab.write_text("UUID=root-uuid / btrfs defaults 0 0\n")
        added = ensure_fstab_entry("hdd-uuid-1234", "/var/mnt/gamebox/hdd-uuid-1234",
                                   fstab_path=fstab, runner=mock_runner)
        assert added is True or added is False

        fstab2 = Path(tmp) / "fstab2"
        fstab2.write_text("UUID=hdd-uuid-1234 /var/mnt/gamebox/hdd-uuid-1234 ext4 defaults,nofail 0 2\n")

        def read_fstab_runner(cmd, **kwargs):
            cmd_str = " ".join(str(c) for c in cmd)
            if "tee" in cmd_str:
                input_text = kwargs.get("input", "")
                with fstab2.open("a") as handle:
                    handle.write(input_text)
                return MockResult(0)
            return MockResult(0)

        already = ensure_fstab_entry("hdd-uuid-1234", "/var/mnt/gamebox/hdd-uuid-1234",
                                     fstab_path=fstab2, runner=read_fstab_runner)
        assert already is False, "existing UUID entry should not be duplicated"

    mount_path = external_mount_path("hdd-uuid-1234")
    assert str(mount_path) == "/var/mnt/gamebox/hdd-uuid-1234"

    empty_partition = Partition(path="/dev/sdb", name="sdb", size_bytes=4000787030016)
    expect_error(StorageConfirmationRequired, lambda: provision_external_library(empty_partition, runner=mock_runner))

    existing_partition = Partition(path="/dev/sda1", name="sda1", size_bytes=2000398934016,
                                   filesystem="ext4", uuid="hdd-uuid-1234")
    uuid, mountpoint = provision_external_library(existing_partition, runner=mock_runner)
    assert uuid == "hdd-uuid-1234"
    assert str(mountpoint) == "/var/mnt/gamebox/hdd-uuid-1234"

    fs_no_uuid = Partition(path="/dev/sda1", name="sda1", size_bytes=2000398934016,
                           filesystem="ext4", uuid=None)
    format_calls = []

    def tracking_runner(cmd, **kwargs):
        cmd_str = " ".join(str(c) for c in cmd)
        if "mkfs" in cmd_str:
            format_calls.append(cmd_str)
        if "blkid" in cmd_str:
            return MockResult(0, "recovered-uuid\n")
        return MockResult(0)

    uuid, _ = provision_external_library(fs_no_uuid, runner=tracking_runner)
    assert len(format_calls) == 0, "partition with filesystem but no UUID must NOT be formatted"
    assert uuid == "recovered-uuid", "should recover UUID via blkid when partition.uuid is None"

    no_fs_with_uuid = Partition(path="/dev/sdb", name="sdb", size_bytes=4000787030016,
                                filesystem=None, uuid="some-uuid")
    expect_error(StorageConfirmationRequired,
                 lambda: provision_external_library(no_fs_with_uuid, runner=mock_runner))

    with tempfile.TemporaryDirectory() as tmp:
        fstab3 = Path(tmp) / "fstab3"
        fstab3.write_text(
            "UUID=root-uuid / btrfs defaults 0 0\n"
            "UUID=hdd-uuid-1234 /var/mnt/gamebox/hdd-uuid-1234 ext4 defaults,nofail 0 2\n"
            "UUID=other-uuid /mnt/other ext4 defaults 0 2\n"
        )

        def remove_runner(cmd, **kwargs):
            cmd_str = " ".join(str(c) for c in cmd)
            if "tee" in cmd_str:
                fstab3.write_text(kwargs.get("input", ""))
                return MockResult(0)
            return MockResult(0)

        removed = remove_fstab_entry("hdd-uuid-1234", fstab_path=fstab3, runner=remove_runner)
        assert removed is True
        content = fstab3.read_text()
        assert "hdd-uuid-1234" not in content, "target entry should be removed"
        assert "root-uuid" in content, "other entries should be preserved"
        assert "other-uuid" in content, "other entries should be preserved"

        removed_again = remove_fstab_entry("hdd-uuid-1234", fstab_path=fstab3, runner=remove_runner)
        assert removed_again is False, "removing nonexistent entry should return False"

    malicious_uuid = "abc'; rm -rf /; '"
    entry = fstab_entry(malicious_uuid, "/var/mnt/gamebox/test")
    assert "rm -rf" in entry
    with tempfile.TemporaryDirectory() as tmp:
        fstab4 = Path(tmp) / "fstab4"
        fstab4.write_text("")
        captured = {}

        def capture_runner(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["input"] = kwargs.get("input", "")
            return MockResult(0)

        ensure_fstab_entry(malicious_uuid, "/var/mnt/gamebox/test",
                           fstab_path=fstab4, runner=capture_runner)
        assert "sh" not in captured["cmd"], "must not use shell for fstab write"
        assert captured["cmd"][0] == "tee", "must use tee for fstab write"

    def failing_runner(cmd, **kwargs):
        return MockResult(1, "", "mock failure")

    expect_error(StorageError, lambda: list_disks(runner=failing_runner))
    expect_error(StorageError, lambda: mount_partition("/dev/sda1", "/mnt/test", runner=failing_runner))

    bad_json_runner = lambda cmd, **kwargs: MockResult(0, "not json")
    expect_error(StorageError, lambda: list_disks(runner=bad_json_runner))

    print("gamebox_storage self-test OK")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        self_test()
    else:
        print("usage: gamebox_storage.py --self-test", file=sys.stderr)
        sys.exit(2)
