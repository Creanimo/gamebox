# gamebox

A Fedora Atomic (Kinoite/KDE) couch gaming appliance built with [BlueBuild](https://blue-build.org/).
Boots straight into Steam Big Picture (gamescope), with Kodi, RetroArch and
gamepad-friendly file management one shortcut away. The Plasma desktop stays
underneath for maintenance.

## Design decisions

- **Base:** `ghcr.io/ublue-os/kinoite-main:latest`
- **Default shell:** autologin user `gamebox` -> Steam Big Picture in gamescope;
  quitting Big Picture reveals the Plasma desktop
- **Unified launcher:** Kodi, file manager (Dolphin + AntiMicroX) and desktop
  mode as non-Steam shortcuts inside Big Picture
- **File management:** Dolphin driven by an AntiMicroX gamepad profile, plus
  Kodi's built-in file manager; USB sticks automount via udisks2
- **Apps (system flatpaks):** Steam, Kodi, RetroArch, AntiMicroX
- **GPU:** proprietary NVIDIA drivers and kernel modules via the BlueBuild
  `akmods` module (`nvidia-driver: nvidia`), matching the `main` kernel of the
  kinoite-main base

## Users and maintenance

- The `gamebox` user (uid/gid 1000) is declared in `files/system/usr/lib/sysusers.d/gamebox.conf`
  and created on boot by systemd-sysusers; its home is `/var/home/gamebox`
  (created via `files/system/usr/lib/tmpfiles.d/gamebox.conf`).
- SDDM autologin (`files/system/etc/sddm.conf.d/10-gamebox-autologin.conf`) starts the
  Plasma Wayland session, and `files/system/etc/xdg/autostart/gamebox-couch-mode.desktop`
  launches Steam Big Picture in gamescope. Quitting Big Picture returns to the
  Plasma desktop.
- `gamebox` is in `wheel` with **passwordless sudo** (`files/system/etc/sudoers.d/gamebox`).
  The account gets the default password `gamebox` on first boot if it still has none
  (`gamebox-default-password.service`, so later `passwd` changes survive reboots) —
  change it with `passwd`, especially if SSH is ever enabled. Autologin is unaffected.
  A polkit rule (`files/system/etc/polkit-1/rules.d/49-gamebox.rules`) lets the active
  local gamebox session administer without prompts, and KDE Wallet is disabled by
  default (`files/system/etc/xdg/kwalletrc`) so no wallet dialog appears at first login.

## couchpotato-setup

Modular startup runner with a pygame couch UI. At login, the autostart entry runs
`couchpotato-setup run`, which executes startup scripts one by one, shows their
progress fullscreen, then counts down ("Starting Steam in 3... 2... 1...") and hands
off to `/usr/bin/gamebox-couch-mode` (gamescope + Big Picture).

- **Script folders:** `/usr/share/couchpotato-setup/scripts` (shipped in the image)
  and `/etc/couchpotato-setup/scripts` (local additions/overrides). Executable files
  run in lexicographic order — use numeric prefixes like `10-system-check`. A file in
  `/etc` with the same name overrides the image version.
- **Status protocol:** scripts print JSON lines to stdout:
  `{"event":"goal","message":"..."}`, `{"event":"progress","message":"..."}`,
  `{"event":"success","message":"..."}`, `{"event":"failure","message":"..."}`.
  Plain text lines are shown as progress messages. A nonzero exit code or a `failure`
  event stops the sequence and shows the failure screen.
- **Controls:** gamepad A / Enter = confirm, gamepad B / Esc = back to desktop.
  On failure: A retries the failed script, B aborts to the Plasma desktop. During the
  countdown: A starts Steam immediately, B aborts. Keyboard works for debugging.
- **Decisions:** stored per user in `~/.config/couchpotato-setup/config.json`
  (`rom_root` for legacy setups, `library_root` for versioned Gamebox Libraries, and
  `countdown_seconds`). `couchpotato-setup config` prints the file path and current
  contents.
- **External disk setup:** on first setup, the user is asked whether they want to
  use an external disk. If yes, KDE Partition Manager (or GNOME Disks) is launched
  for formatting and mounting — couchpotato-setup never formats, partitions, or
  mounts disks itself. On return, mounted filesystems under `/mnt`, `/media`,
  `/run/media`, and `/var/mnt` are shown as adoption candidates. Picking one
  creates the library layout and marker on that path — either at the mount root
  or in a chosen sub-folder. Declining provisions
  `/var/home/gamebox/GameboxLibrary` (internal) automatically. Set
  `GAMEBOX_NO_DISK_CHOOSER=1` to skip the external disk prompt.
- **First-run ROM folder picker:** `--pick-rom-folder` opens a fullscreen folder
  browser for explicit legacy ROM folder selection. D-pad/arrow keys navigate,
  A/Enter enters a sub-folder or confirms "[Use this folder]", B/Esc cancels to the
  desktop. The folder-to-emulator mapping from `rom-systems.json` is displayed
  read-only above the controls. `--rom-root PATH` sets the folder directly.
  The choice is exported to startup scripts as `COUCHPOTATO_ROM_ROOT` (and
  `GAMEBOX_ROM_ROOT` for the scanner). A configured `library_root` instead derives
  `<library_root>/ROMs` and exports the library identity for validation.
- **Library availability UI:** when the configured library is unavailable, a dialog
  offers Retry, Start Steam Anyway (skips library-dependent scripts for the session
  only), and Return to Desktop. The saved location is never changed. Text mode
  offers the same choices via an `r/s/d` prompt. If the saved configuration file
  itself is unreadable or invalid, a Configuration Error dialog offers only Return
  to Desktop and Steam is never started; the previous config is kept as
  `config.json.bak` and saves are validated before being written atomically.
- **Gamebox Library:** the versioned configuration, marker format, availability
  rules, and phased rollout are documented in [docs/gamebox-library.md](docs/gamebox-library.md).
- **Library app integration:** with a versioned library configured, startup scripts
  grant Steam flatpak access to `<library_root>/Steam` (add it as a library folder
  via Steam's guided Settings > Storage) and Kodi flatpak access to `<library_root>`,
  and idempotently add `Gamebox Movies`/`Gamebox TV`/`Gamebox Music` sources to Kodi.
  These scripts are library-dependent: they are skipped when the library is
  unavailable and never run against an invalid library.
- **Storage management:** `couchpotato-setup storage` shows the library location,
  device, availability, and free space, and moves the library between internal
  storage and an external disk via a checked copy (free-space check, per-file size
  checks, full verification pass). The saved location only changes after a verified
  copy and explicit confirmation; original files are kept until then, and failed
  migrations leave config and files untouched. Steam games are moved with Steam's
  own Storage manager, not by the migrator.
- **CLI:** `couchpotato-setup list`, `couchpotato-setup config`,
  `couchpotato-setup storage [--no-gui]`,
  `couchpotato-setup run [--scripts-dir DIR] [--no-gui] [--handoff CMD]
  [--no-countdown] [--rom-root PATH] [--pick-rom-folder]`,
  `couchpotato-setup self-test`.
  Without pygame (or on SSH), it falls back to a text mode so startup never bricks.
- **Logs:** `~/.local/state/couchpotato-setup/startup.log`.
- **Log-style UI:** startup output is an append-only, auto-scrolling log. Each script
  gets a spinner line, progress messages appear below it, and a check or cross line
  closes it out. Countdown numbers, ROM ingestion results, and config-saved messages
  are log lines too, so the overview always shows the whole history. D-pad/arrow keys
  scroll back through older lines.
- **Theme:** `couchpotato_theme.py` provides a dark aurora background (slow blurred
  color drift plus faint dust), rounded translucent panels, white text and borders,
  drawn status icons, and Big Picture-style focus rings/key caps. The single accent
  color is configurable with `"accent": "#7AA2F7"` in `config.json`; status colors are
  used only for running/success/failure. `"animations": false` enables reduce-motion
  (static background, no spinner rotation). UI scales with window height for 4K.
- **Screenshots:** `couchpotato-setup screenshot [OUT_DIR]` renders the log, countdown,
  failure, and picker screens to PNGs headlessly (SDL dummy driver).
  `COUCHPOTATO_SCREENSHOT_SIZE=3840x2160` renders at 4K; `COUCHPOTATO_THEME` overrides
  the theme module path for development.
- Requires `python3-pygame` (installed via the `dnf` module). The GUI itself needs
  validation on a real Plasma session (fullscreen SDL under Wayland, gamepad mapping).
## Emulation

- **GBA / N64:** RetroArch flatpak with the mGBA and Mupen64Plus-Next cores
- **PS2:** PCSX2 flatpak (`net.pcsx2.PCSX2`)
- **Wii / GameCube:** native `dolphin-emu` from the official Fedora repos, so real
  Wiimotes work without flatpak sandbox limitations
- ROMs live in `<library_root>/ROMs/{gba,n64,ps2,wii}` (default:
  `/var/home/gamebox/GameboxLibrary/ROMs`), BIOS files in
  `/var/home/gamebox/Emulation/BIOS` (PS2 needs your own dump)
- At every login, the `20-emulation` startup script (run by couchpotato-setup with
  visible progress) grants RetroArch and PCSX2 access to the selected ROM folder and
  USB (`/run/media`) paths and runs `gamebox-rom-scan.py`, which regenerates Steam
  non-Steam shortcuts from the ROM folders. New ROMs appear in Big Picture on the next
  login; shortcuts not tagged `gamebox` are preserved, and playtime/custom icons of
  managed shortcuts survive rescans. A backup of the previous `shortcuts.vdf` is kept
  as `shortcuts.vdf.gamebox-bak`.
- The scanner accepts legacy `rom_root` settings and versioned `library_root` settings.
  Missing paths, invalid settings, mismatched library markers, wrong filesystem UUIDs,
  and unusable permissions stop the scan before shortcuts are read or written. New
  library mode requires a `.gamebox-library` marker with a matching library ID.
- Cores are **pinned and vendored** in the repo at
  `files/system/usr/share/gamebox/retroarch/cores` (mGBA and Mupen64Plus-Next) and shipped
  into the image at `/usr/share/gamebox/retroarch/cores` via the files module, so image
  builds are reproducible and need no network. `files/system/usr/share/gamebox/cores-manifest.json`
  records each core's version (nightly date), SHA-256 and download URL.
- On login, `20-emulation` runs `gamebox-core-manager.py sync-image`, which installs missing
  cores into RetroArch's user core directory and replaces user cores when the image carries a
  newer version (the previous core is kept as `<core>.gamebox-bak`). A newer user core
  installed by the updater is never downgraded by an older image. Version state lives in
  `~/.config/gamebox/cores-state.json`.
- The `15-core-update` startup script runs `gamebox-core-manager.py check-update`: it fetches
  the manifest from the repo's `main` branch on GitHub and, when a core there is newer than
  the installed one, downloads it, verifies the SHA-256 and installs it atomically (previous
  core kept as `.gamebox-bak`). Successful checks are throttled to once per
  `GAMEBOX_CORE_UPDATE_INTERVAL` (default 7 days, retries at most hourly), metered connections
  are skipped, and network or checksum failures never block startup — existing cores keep
  working. Run `/usr/libexec/gamebox-core-manager.py check-update --now` to check manually and
  `... --self-test` to verify the manager end to end.
- To refresh the pinned cores, run `files/scripts/fetch-retroarch-cores.sh` (maintainer tool,
  not executed during image builds): it downloads the current libretro buildbot nightlies into
  the vendored directory and rewrites the manifest with fresh dates and checksums. Review and
  commit the result; devices pick the new cores up via the update check or the next image.
- ROMs whose core is still missing are skipped with a warning on the console log.
- Launch commands per system are configured in
  `/usr/share/gamebox/rom-systems.json`; copy it to `/etc/gamebox/rom-systems.json`
  to override. Automatic box art is not included yet.
- Run `gamebox-rom-scan.py --self-test` to verify the generator end to end.

## Installation

On an existing Fedora Atomic system:

```bash
bootc switch ghcr.io/creanimo/gamebox:latest
systemctl reboot
```

## Building an installer ISO

```bash
sudo bluebuild generate-iso --iso-name gamebox.iso --variant kinoite image ghcr.io/creanimo/gamebox:latest
```

Always pass `--variant kinoite`: the installer then matches the Kinoite base image and
skips the user-creation prompt. That prompt is redundant for gamebox — the system
autologins as the pre-created `gamebox` user (passwordless sudo) straight into Steam
Big Picture, so an extra installer-created account would never be used. The kinoite
variant normally relies on first-boot setup, which costs nothing here because there is
no login screen to get past. Note the ISO is installer media only; it contains no live
session of gamebox.

## Roadmap

- [x] Scaffold: recipe, build workflow, core flatpaks
- [x] Core couch config: `gamebox` user, SDDM autologin, boot-to-Big-Picture
- [ ] USB automount polish, AntiMicroX profile, non-Steam shortcuts
- [x] Emulation foundation: GBA/N64 (RetroArch), PS2 (PCSX2), Wii (native Dolphin), boot-time ROM scan
- [ ] Box art automation, save/shader polish, Wiimote validation on hardware
- [x] Signed images (cosign)
- [x] couchpotato-setup: modular startup runner with pygame UI
- [x] First-run ROM folder picker with sub-folders and per-user JSON decisions
- [x] Dark aurora theme, terminal-log UI, configurable accent, 4K scaling, PNG screenshots
- [x] Gamebox Library phase 1: versioned configuration and fail-closed ROM scanning
- [x] Gamebox Library phase 2: internal fallback and startup availability UI
- [x] Gamebox Library phase 3: external disk adoption via KDE Partition Manager handoff
- [x] Gamebox Library phase 4: Steam library access, idempotent Kodi media sources
- [x] Gamebox Library phase 5: `couchpotato-setup storage` with checked, verified library migrations
- [ ] USB ROM import
- [ ] First-run screens (Wi-Fi, Wiimote pairing) and more startup scripts
- [ ] Automatic updates, rollback checks

## Verification

Run the Python self-tests from the repository root:

```bash
python3 -B files/system/usr/libexec/gamebox_library.py --self-test
python3 -B files/system/usr/libexec/gamebox_storage.py --self-test
python3 -B files/system/usr/libexec/gamebox-rom-scan.py --self-test
python3 -B files/system/usr/libexec/gamebox-kodi-sources.py --self-test
python3 -B files/system/usr/libexec/gamebox_migrate.py --self-test
python3 -B files/system/usr/libexec/couchpotato-setup self-test
python3 -B files/system/usr/libexec/gamebox-core-manager.py --self-test
```

Images are built by the BlueBuild GitHub Action on every push, PR and daily at
06:00 UTC.

Images are signed with [Sigstore cosign](https://www.sigstore.dev/). The private
key lives in the `SIGNING_SECRET` Actions secret (never committed); the public
key is committed as `cosign.pub` in the repo root.

Verify an image:

```bash
cosign verify --key cosign.pub ghcr.io/creanimo/gamebox:latest
```
