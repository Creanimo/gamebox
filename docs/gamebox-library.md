# Gamebox Library

Gamebox Library is the known location for bulk user content. It gives Steam, emulation, and Kodi one logical storage location without making applications manage disk discovery, mounting, or availability.

This document is the implementation plan and session handoff. Complete one phase at a time, update the phase status and handoff section, and run the verification commands before stopping.

## Product decisions

- The library contains ROMs, Steam game data, movies, TV, music, and similar user content.
- Saves, save states, BIOS files, shaders, caches, and application configuration remain app-managed, normally under `/var/home/gamebox`.
- Internal storage and an HDD are equivalent library locations. Internal storage is a first-class fallback, not a reduced-functionality mode.
- Applications consume a configured `library_root`; they do not independently discover storage devices.
- The desired location and current availability are separate. A temporarily missing HDD must not rewrite the configured location.
- Changing between internal and external storage is an explicit Settings action. Automatic failover and automatic migration are not allowed.
- Formatting or erasing a disk always requires separate, explicit confirmation. Existing filesystems are adopted without erasure when possible.
- An unavailable library must never cause a ROM rescan or a shortcut rewrite. There is no user-facing “scan anyway” or “reset library” option.
- “Start Steam Anyway” is a session-only choice. It skips library-dependent work without changing the saved location.
- Steam retains control of its own library metadata and game moves. Gamebox must not move Steam games behind Steam's back.

## Library contract

Both internal and external locations use the same relative layout:

```text
Gamebox Library
├── .gamebox-library
├── ROMs
│   ├── gba
│   ├── n64
│   ├── ps2
│   └── wii
├── Steam
├── Movies
├── TV
└── Music
```

Planned location roots:

- Internal: `/var/home/gamebox/GameboxLibrary`
- HDD: `/var/mnt/gamebox`

Derived application paths:

- ROM scanner and emulators: `<library_root>/ROMs`
- Steam game data: `<library_root>/Steam`, with Steam creating and managing `steamapps`
- Kodi sources: `<library_root>/Movies`, `<library_root>/TV`, and `<library_root>/Music`

Use real configured paths for Flatpak filesystem access. A home-directory symlink alone is not sufficient.

## Configuration contract

Existing installations may contain only `rom_root`. This is legacy compatibility mode and must continue to work.

Version 1 library settings use this shape:

```json
{
  "config_version": 1,
  "library_root": "/var/mnt/gamebox",
  "library_device_uuid": "filesystem-uuid-for-an-external-library",
  "library_id": "stable-random-library-id"
}
```

- `library_root` is the desired location and remains unchanged during temporary outages.
- `library_id` matches the ID in `.gamebox-library` and prevents a different disk from being accepted at the same path.
- `library_device_uuid` is required for an externally provisioned HDD and optional for an internal library.
- `rom_root` is derived as `<library_root>/ROMs` in library mode.
- Explicit legacy ROM-path overrides remain supported for compatibility.
- Invalid or unsupported library settings fail closed rather than falling back to an empty location.

The marker file contains:

```json
{
  "format_version": 1,
  "library_id": "stable-random-library-id"
}
```

Legacy mode does not require a marker, but it still refuses to scan when the configured ROM directory is missing or inaccessible. It cannot distinguish a disconnected disk from a stale mount-point directory that still contains matching folders. Full wrong-disk and stale-mount protection therefore applies to versioned library mode; migrating existing external libraries is a Phase 2/3 priority. New library mode requires the directory layout, marker, matching library ID, expected filesystem UUID when configured, and usable permissions.

System-level mount metadata may live outside the per-user Couchpotato settings. There must still be one logical library choice, with application-specific configuration derived from it.

## Availability behavior

The startup checker distinguishes at least these states:

- **Ready:** the expected library is mounted where applicable, identifiable, readable, and writable.
- **Unavailable:** the configured device, mount, root, or marker is missing or does not match.
- **Degraded:** the library is read-only, has incorrect permissions, or otherwise cannot be used safely.
- **Legacy:** an existing `rom_root` configuration is in compatibility mode; missing paths still fail closed.

For an unavailable or degraded external library, Couchpotato will eventually offer Retry, Start Steam Anyway, and Return to Desktop. Starting Steam anyway skips only library-dependent work and leaves shortcuts untouched. This UI is Phase 2; until then, validation failure may block startup.

The ROM scanner independently enforces the same safety rules. A UI bypass must never be able to make the scanner write shortcuts for an unavailable library.

## Phases

Each phase should be independently committable and shippable. Do not combine later-phase UI or provisioning work into an earlier phase unless the plan is explicitly updated.

### Phase 1 — Library model and data-loss protection

Status: **complete**

Tasks:

- [x] Add a shared, dependency-free library configuration and validation helper.
- [x] Support versioned `library_root` settings and derive the ROM path from them.
- [x] Preserve existing `rom_root` settings and environment overrides in legacy mode.
- [x] Add marker, library ID, filesystem UUID, path, and permission validation.
- [x] Make ROM scanning fail before reading or writing shortcuts when validation fails.
- [x] Make invalid library settings fail closed in Couchpotato and the scanner.
- [x] Add self-tests for legacy compatibility, valid libraries, missing paths, incomplete layouts, missing or mismatched markers, wrong filesystem UUIDs, invalid settings, and read-only libraries.
- [x] Document the new configuration and verification commands.

Exit criteria:

- Existing legacy configurations still scan successfully when their ROM directory is available.
- Valid version 1 libraries scan through the derived `<library_root>/ROMs` path.
- Every unavailable or invalid library test leaves an existing `shortcuts.vdf` byte-for-byte unchanged.
- No disk formatting, mounting, internal-library provisioning, Steam library registration, Kodi configuration, or availability UI is included.

Implementation notes:

- `files/system/usr/libexec/gamebox_library.py` owns settings loading, library resolution, marker validation, filesystem UUID lookup, and permission checks.
- `gamebox-rom-scan.py` resolves and validates the library before looking up Steam userdata or reading `shortcuts.vdf`.
- `couchpotato-setup` derives ROM paths for versioned libraries. Explicit legacy picker and `--rom-root` choices remove library identity fields and retain the old override behavior.
- `GAMEBOX_LIBRARY_ROOT`, `GAMEBOX_LIBRARY_ID`, and `GAMEBOX_LIBRARY_DEVICE_UUID` carry versioned identity to startup scripts. Legacy ROM environment variables remain supported.
- Legacy mode cannot detect every stale mount point because it has no recorded device identity. Do not claim full outage protection for legacy external paths; migrate them to versioned libraries in the next phases.
- Verification passed: all four Python self-tests, compilation of changed Python files, `bash -n` for shell scripts, and `git diff --check`. Real mount, device, and gamepad testing remains for the relevant later phases.

### Phase 2 — Internal fallback and startup availability UI

Status: **complete**

Tasks:

- [x] Provision `/var/home/gamebox/GameboxLibrary` with the standard layout and marker.
- [x] Make internal storage the default when no external library is selected.
- [x] Migrate or compatibly interpret existing home-directory ROM locations.
- [x] Add the Couchpotato availability checker before library-dependent startup scripts.
- [x] Add Retry, Start Steam Anyway, and Return to Desktop choices.
- [x] Skip only library-dependent work when Start Steam Anyway is selected.
- [x] Keep the saved external location unchanged across reboots and outages.
- [x] Add GUI, text-mode, and scanner integration tests.

Exit criteria:

- A fresh system without an HDD works entirely on internal storage.
- An unavailable HDD produces the availability screen and never invokes the scanner.
- Start Steam Anyway leaves shortcuts unchanged and does not persist a location change.
- Retry can recover without rebooting.

Implementation notes:

- `gamebox_library.py` gains `provision_library()`, `ensure_internal_library()`, `internal_library_settings()`, `generate_library_id()`, and `detect_legacy_rom_content()`. The standard layout (`ROMs/{gba,n64,ps2,wii}`, `Steam`, `Movies`, `TV`, `Music`) and `.gamebox-library` marker are created idempotently; an existing marker's `library_id` is preserved.
- `resolve_library()` gains a `provision_internal` parameter (default `True`). When no library or legacy ROM root is configured, it provisions and returns the internal library. The ROM scanner passes `provision_internal=False` so it always fails closed.
- `couchpotato-setup` gains `check_library_availability()`, `filter_library_scripts()`, `ensure_library_config()`, `text_availability_prompt()`, and `run_text_with_availability()`. `LIBRARY_DEPENDENT_SCRIPTS` marks `20-emulation` as requiring the library.
- The GUI starts in an `availability` mode. When the library check fails, `theme.draw_availability()` renders a dialog with Retry, Start Steam Anyway, and Return to Desktop options (gamepad/keyboard navigable). Start Steam Anyway filters out library-dependent scripts for the session only; the saved configuration is not modified.
- Text mode uses `run_text_with_availability()` with an `r/s/d` prompt. Non-interactive mode defaults to Return to Desktop.
- `resolve_text_rom_root()` and `run_gui()` auto-provision the internal library when no ROM root or library is configured. The folder picker remains available via `--pick-rom-folder` for explicit legacy overrides.
- Existing `rom_root` configurations continue in legacy mode untouched. `detect_legacy_rom_content()` identifies existing ROM files under the legacy default path for future migration workflows.
- Verification passed: all four Python self-tests, compilation of changed Python files, `bash -n` for shell scripts, and `git diff --check`. Real HDD, mount, and gamepad testing remains for Phase 3.

### Phase 3 — External disk setup via desktop tools, first-boot onboarding

Status: **complete**

**Design decision:** Disk formatting, partitioning, and mounting are **never** performed by couchpotato-setup. These destructive operations are handed off to KDE Partition Manager (or GNOME Disks), which provides mature, well-tested confirmation flows. The couch UI only adopts already-mounted filesystems — its only write operations are `mkdir` and writing a marker file.

Tasks:

- [x] Ask the user on first setup whether they want to use an external disk (no automatic HDD detection).
- [x] Hand off to KDE Partition Manager for disk formatting, partitioning, and mounting.
- [x] On return, discover mounted filesystems under user-accessible paths (`/mnt`, `/media`, `/run/media`, `/var/mnt`).
- [x] Let the user pick a mounted filesystem to adopt as the Gamebox Library.
- [x] Adopt flow only creates the standard layout + marker on the mounted path — no formatting, no mounting, no fstab editing.
- [x] Generate and store the library ID and marker on the adopted filesystem.
- [x] Declining external setup leaves the Phase 2 internal fallback fully functional.
- [x] A suddenly unavailable HDD still triggers the Phase 2 availability warning and halts the jump into Steam.

Exit criteria:

- No destructive disk operation (format, partition, mount, fstab) exists anywhere in couchpotato-setup or its helper modules.
- A user can adopt an already-mounted HDD from the couch UI without using a shell.
- Declining setup leaves the Phase 2 internal fallback fully functional.
- An unavailable HDD produces the availability screen and never invokes the scanner.

Implementation notes:

- `gamebox_storage.py` is now **read-only discovery only**. It owns `list_disks()` (via `lsblk --json`), `find_mounted_filesystems()` (via `findmnt --json`), eligibility filtering, and size formatting. All formatting, mounting, fstab, and ownership code has been removed.
- `MountedFilesystem` dataclass carries source device, mount target, filesystem type, size, and available space.
- Mounted filesystem discovery filters to user-accessible prefixes (`/mnt`, `/media`, `/run/media`, `/var/mnt`) and excludes system mounts. Minimum size filter (8 GiB) applies.
- First-setup flow: ask "Set up an external disk?" → if yes, launch `partitionmanager` (fallback: `gnome-disks`, both shipped in the image) → wait for user to return → rescan mounted filesystems → show candidates + internal option → user picks a mount and either its root or a sub-folder → adopt.
- Adoption (`adopt_mounted_library()`) validates the mountpoint (mount root or a sub-folder of a user-accessible mount under `/mnt`, `/media`, `/run/media`, `/var/mnt`), creates the standard layout via `gamebox_library.provision_library()`, and saves config with `library_root`, `library_id`, and `library_device_uuid` (resolved via `findmnt`; adoption is refused if the UUID cannot be determined). Provisioning failures (e.g. a mount that vanished mid-flow) surface as `StorageError`. No sudo is needed — the user mounted the filesystem through the desktop tool.
- The Phase 2 availability UI is unchanged. If the adopted HDD becomes unavailable (unplugged, unmounted), the availability dialog appears and the scanner is never invoked.
- `GAMEBOX_NO_DISK_CHOOSER=1` env var skips the external disk prompt entirely (used in self-tests and for users who only want internal storage).
- GUI uses `run_choice_dialog()` for all choices. Text mode uses simple `y/N` and numbered prompts. Non-interactive mode defaults to internal storage.

### Phase 4 — Steam, emulation, and Kodi integration

Status: **complete**

Tasks:

- [x] Derive emulator and Flatpak filesystem permissions from `library_root`.
- [x] Prepare Steam library storage and Flatpak access.
- [x] Prefer guided Steam Storage setup initially; automate `libraryfolders.vdf` only after real-hardware validation and only while Steam is stopped.
- [x] Preserve existing Steam libraries and internally installed games.
- [x] Add idempotent Kodi sources and Flatpak access for media folders.
- [x] Prevent Kodi and ROM scans while the library is unavailable.
- [ ] Validate launching ROM shortcuts through Steam from both internal and external libraries.

Exit criteria:

- ROMs, Steam games, and media use the same configured library root.
- Application state remains under home.
- Missing storage does not trigger application library rescans or remove existing configuration.

Implementation notes:

- New library-dependent startup scripts: `25-steam-library` grants the Steam flatpak access to `<library_root>/Steam` and prints guided Storage settings instructions — `libraryfolders.vdf` is deliberately not written automatically; existing Steam libraries and internally installed games are untouched. `30-kodi-sources` grants the Kodi flatpak access to `<library_root>` and runs `gamebox-kodi-sources.py`.
- `gamebox-kodi-sources.py` resolves and validates the library fail-closed (env identity or saved settings, `provision_internal=False`), creates the `Movies`/`TV`/`Music` folders if missing, and idempotently adds `Gamebox Movies`/`Gamebox TV`/`Gamebox Music` to Kodi's `sources.xml` (atomic write, only when changed, existing custom sources preserved). Legacy `rom_root` mode derives media folders from the ROM root's parent.
- `LIBRARY_DEPENDENT_SCRIPTS` now covers `20-emulation`, `25-steam-library`, and `30-kodi-sources`: "Start Steam Anyway" skips all of them for the session, and the scanner/Kodi helper independently refuse to run against an unavailable library.
- Emulator Flatpak permissions continue to be derived from the resolved ROM root, which is `<library_root>/ROMs` in library mode.
- Verification passed: all Python self-tests (including the new Kodi helper), `bash -n` on the new scripts, compilation, and `git diff --check`. Real-hardware validation of launching ROM shortcuts through Steam from internal and external libraries remains open.

### Phase 5 — Ongoing storage management and migration

Status: **complete** (hotplug/safe-removal handling deferred until real-hardware validation)

Tasks:

- [x] Add Settings → Storage with location, device, availability, and free-space information.
- [x] Add explicit internal ↔ HDD location changes.
- [x] Add checked copy/migrate workflows with progress and free-space validation.
- [x] Keep original files until a migration is verified and confirmed.
- [x] Use Steam's own mechanisms for Steam game movement.
- [ ] Consider hotplug handling and safe removal only after the preceding phases are stable.

Exit criteria:

- Users can change library locations without shell access or silent data movement.
- Failed migrations leave the original configuration and files intact.

Implementation notes:

- New `couchpotato-setup storage [--no-gui]` subcommand (GUI choice dialogs or text menu; non-interactive mode is status-only and never changes anything) provides the Settings → Storage screen: current location, mode, library ID, device UUID, availability, used and free space (`gamebox_migrate.library_status()`), plus explicit moves to internal storage or an adopted external disk.
- Moves go through `gamebox_migrate.migrate_library()`: free-space check against the destination, file-by-file copy with per-file size checks and progress callbacks, then a full verification pass comparing every copied file. The top-level `Steam` folder and the `.gamebox-library` marker are excluded from the copy — Steam games are moved with Steam's own Storage manager, and the destination keeps its own marker identity.
- The saved configuration is only rewritten after a verified copy and an explicit confirm (`migrate_to_library()`); failed or cancelled migrations leave both the config and the original files untouched. Old files are kept by default; removal (`cleanup_source()`) only deletes files verified present at the destination and preserves the source marker.
- External adoption inside the storage flow is provisional (`save=False`): the config still points at the old library until the migration verifies and the user confirms the switch.
- Verification passed: all Python self-tests (including `gamebox_migrate.py`), `bash -n`, compilation, `git diff --check`. Hotplug and safe-removal UX remain deferred.

## Verification

Run the relevant self-tests after every phase:

```bash
python3 -B files/system/usr/libexec/gamebox_library.py --self-test
python3 -B files/system/usr/libexec/gamebox_storage.py --self-test
python3 -B files/system/usr/libexec/gamebox-rom-scan.py --self-test
python3 -B files/system/usr/libexec/gamebox-kodi-sources.py --self-test
python3 -B files/system/usr/libexec/gamebox_migrate.py --self-test
python3 -B files/system/usr/libexec/couchpotato-setup self-test
python3 -B files/system/usr/libexec/gamebox-core-manager.py --self-test
```

Also run `bash -n` on changed shell scripts and compile changed Python files. GUI changes require headless screenshot coverage where practical and validation in a real Plasma session with a gamepad. Storage provisioning requires real-hardware or virtual-machine testing; self-tests alone are not sufficient.

## Current handoff

- Last completed phase: 5 — ongoing storage management and migration (`couchpotato-setup storage`).
- Current phase: none remaining in this plan — hotplug/safe-removal handling and real-hardware validation (ROM shortcuts through Steam, HDD unplug behavior, gamepad navigation of all dialogs) are the open follow-ups.
- Preserve the Phase 1 scanner guard as an independent safety boundary; the Phase 2 UI must never be the only protection against an unavailable-library rescan. The scanner runs with `provision_internal=False` and fails closed.
- **No destructive disk operations exist in couchpotato-setup.** Format/partition/mount are delegated to KDE Partition Manager. The couch UI only adopts already-mounted filesystems (mkdir + marker write).
- Legacy migration: `detect_legacy_rom_content()` identifies existing ROM files under `/var/home/gamebox/Emulation/ROMs`. A checked copy/migrate workflow is planned for Phase 5.
- Steam registration decision: guided Steam Storage setup is the shipped behavior; `libraryfolders.vdf` automation is deferred until real-hardware validation, and only while Steam is stopped.
