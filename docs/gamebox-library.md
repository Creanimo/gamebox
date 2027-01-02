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

### Phase 3 — HDD discovery, provisioning, and first-boot onboarding

Status: **complete** (self-tests with mocked hardware; real-hardware validation still required)

Tasks:

- [x] Add privileged storage helpers for discovery, formatting, persistent mounting, ownership, and folder creation.
- [x] Exclude system, installer, and removable disks from automatic recommendations.
- [x] Handle multiple disks and existing filesystems without silent selection or erasure.
- [x] Require separate confirmation before erasing any disk.
- [x] Mount external libraries by filesystem UUID with non-blocking boot behavior.
- [x] Generate and store the library ID and marker.
- [x] Replace the first-run ROM-folder question with a Gamebox Library location choice.
- [x] Test fresh install, reboot persistence, cancellation, existing data, and multiple-disk cases (via mocked command runner; real-hardware testing still needed).

Exit criteria:

- A user can set up one eligible HDD from the couch UI without using a shell. *(UI implemented; real-hardware validation pending.)*
- No destructive action occurs without explicit confirmation. *(Enforced by `StorageConfirmationRequired` and typed `ERASE` confirmation.)*
- The configured library survives reboot and validates after mounting. *(fstab entry with `nofail` + UUID mount; real reboot testing pending.)*
- Declining setup leaves the Phase 2 internal fallback fully functional. *(Verified by self-tests.)*

Implementation notes:

- New module `files/system/usr/libexec/gamebox_storage.py` owns block device discovery (`lsblk --json`), eligibility filtering, partition inspection, formatting, mounting, fstab management, and ownership. All subprocess calls go through an injectable `runner` for testing; production uses `sudo --non-interactive` for privileged operations (the gamebox user has passwordless sudo per `sudoers.d/gamebox`).
- Eligibility rules: excludes system disks (any partition mounted at `/`, `/boot`, `/var`, `/etc`, `/usr`, `/home`, `/var/home`, `/opt`, `/srv`, `/root`), removable disks, installer media (ISO9660 or label heuristics), read-only disks, and disks smaller than 8 GiB.
- `Disk` and `Partition` dataclasses carry device path, size, model, transport, filesystem, UUID, and mountpoint. `Disk.display_name` combines model + human-readable size + path for UI display.
- Formatting requires `confirmed=True` — `format_disk()` raises `StorageConfirmationRequired` otherwise. The GUI shows a dedicated confirmation dialog with a warning; text mode requires typing `ERASE`.
- External libraries mount at `/var/mnt/gamebox/<uuid>`. fstab entries use `defaults,nofail,x-systemd.device-timeout=10s` for non-blocking boot. `ensure_fstab_entry()` is idempotent (skips if UUID already present).
- `provision_hdd_library()` in `couchpotato-setup` orchestrates: mount → `gamebox_library.provision_library()` (creates layout + marker) → `chown gamebox:gamebox` → fstab entry → save config with `library_root`, `library_id`, `library_device_uuid`.
- `should_offer_library_choice()` returns True only when no library/legacy config exists AND eligible disks are found. `GAMEBOX_NO_DISK_CHOOSER=1` env var disables the chooser (used in self-tests).
- GUI: `run_choice_dialog()` is a generic navigable option list (skips disabled entries). `run_library_location_chooser()` offers Internal + each eligible HDD + "Decide later". `run_format_confirmation()` shows a red warning dialog with Cancel / ERASE options. Theme gains `draw_choice()` with title, subtitle, warning banner, scrollable options, and focus rings.
- Text mode: `text_library_location_prompt()` offers numbered choices; `text_format_confirmation()` requires typing `ERASE`. Non-interactive mode defaults to internal storage.
- Verification passed: all five Python self-tests (including new `gamebox_storage.py`), compilation, `bash -n`, `git diff --check`. **Real-hardware or VM testing is still required** for actual disk formatting, mounting, fstab persistence, and reboot validation.

### Phase 4 — Steam, emulation, and Kodi integration

Status: **not started**

Tasks:

- [ ] Derive emulator and Flatpak filesystem permissions from `library_root`.
- [ ] Prepare Steam library storage and Flatpak access.
- [ ] Prefer guided Steam Storage setup initially; automate `libraryfolders.vdf` only after real-hardware validation and only while Steam is stopped.
- [ ] Preserve existing Steam libraries and internally installed games.
- [ ] Add idempotent Kodi sources and Flatpak access for media folders.
- [ ] Prevent Kodi and ROM scans while the library is unavailable.
- [ ] Validate launching ROM shortcuts through Steam from both internal and external libraries.

Exit criteria:

- ROMs, Steam games, and media use the same configured library root.
- Application state remains under home.
- Missing storage does not trigger application library rescans or remove existing configuration.

### Phase 5 — Ongoing storage management and migration

Status: **not started**

Tasks:

- [ ] Add Settings → Storage with location, device, availability, and free-space information.
- [ ] Add explicit internal ↔ HDD location changes.
- [ ] Add checked copy/migrate workflows with progress and free-space validation.
- [ ] Keep original files until a migration is verified and confirmed.
- [ ] Use Steam's own mechanisms for Steam game movement.
- [ ] Consider hotplug handling and safe removal only after the preceding phases are stable.

Exit criteria:

- Users can change library locations without shell access or silent data movement.
- Failed migrations leave the original configuration and files intact.

## Verification

Run the relevant self-tests after every phase:

```bash
python3 -B files/system/usr/libexec/gamebox_library.py --self-test
python3 -B files/system/usr/libexec/gamebox_storage.py --self-test
python3 -B files/system/usr/libexec/gamebox-rom-scan.py --self-test
python3 -B files/system/usr/libexec/couchpotato-setup self-test
python3 -B files/system/usr/libexec/gamebox-core-manager.py --self-test
```

Also run `bash -n` on changed shell scripts and compile changed Python files. GUI changes require headless screenshot coverage where practical and validation in a real Plasma session with a gamepad. Storage provisioning requires real-hardware or virtual-machine testing; self-tests alone are not sufficient.

## Current handoff

- Last completed phase: 3 — HDD discovery, provisioning, and first-boot onboarding (self-tests only; real-hardware validation pending).
- Current phase: 4 — Steam, emulation, and Kodi integration.
- Next action: derive emulator and Flatpak filesystem permissions from `library_root`, prepare Steam library storage, and add idempotent Kodi sources for media folders.
- Preserve the Phase 1 scanner guard as an independent safety boundary; the Phase 2 UI must never be the only protection against an unavailable-library rescan. The scanner runs with `provision_internal=False` and fails closed.
- **Real-hardware testing needed for Phase 3:** actual disk formatting, mounting by UUID, fstab persistence across reboots, and the full couch-UI provisioning flow on a machine with a spare HDD.
- Legacy migration: `detect_legacy_rom_content()` identifies existing ROM files under `/var/home/gamebox/Emulation/ROMs`. A checked copy/migrate workflow is planned for Phase 5.
- Steam registration decision: deferred to Phase 4; guided Steam Storage setup is the current recommendation.
