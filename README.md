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
- `gamebox` is in `wheel` with **passwordless sudo** (`files/system/etc/sudoers.d/gamebox`),
  since the account has no password for an appliance-style autologin setup.
  Remove that drop-in and set a password if you prefer password-authenticated sudo.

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
  (`rom_root`, `countdown_seconds`). `couchpotato-setup config` prints the file path
  and current contents.
- **First-run ROM folder picker:** if `rom_root` is unset, a fullscreen folder browser
  asks where to discover ROMs. D-pad/arrow keys navigate, A/Enter enters a sub-folder
  or confirms "[Use this folder]", B/Esc cancels to the desktop. The folder-to-emulator
  mapping from `rom-systems.json` is displayed read-only above the controls.
  `--rom-root PATH` sets the folder directly, `--pick-rom-folder` reopens the picker.
  The choice is exported to startup scripts as `COUCHPOTATO_ROM_ROOT` (and
  `GAMEBOX_ROM_ROOT` for the scanner).
- **CLI:** `couchpotato-setup list`, `couchpotato-setup config`,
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
- **Bluefin/pip troubleshooting:** if pip tries to compile pygame and fails on
  X11/SDL headers (no wheel for the host Python), do not build it on the host. Use a
  Fedora distrobox (`distrobox create -n gamebox-ui -i
  registry.fedoraproject.org/fedora-toolbox:latest`, then `distrobox enter gamebox-ui`
  and `sudo dnf install python3-pygame git`), or try the drop-in `pygame-ce` package
  with `python3 -m pip install --user --only-binary=:all: pygame-ce`. The screenshot
  command is identical in both cases.
- Requires `python3-pygame` (installed via the `dnf` module). The GUI itself needs
  validation on a real Plasma session (fullscreen SDL under Wayland, gamepad mapping).
## Emulation

- **GBA / N64:** RetroArch flatpak with the mGBA and Mupen64Plus-Next cores
- **PS2:** PCSX2 flatpak (`net.pcsx2.PCSX2`)
- **Wii / GameCube:** native `dolphin-emu` from the official Fedora repos, so real
  Wiimotes work without flatpak sandbox limitations
- ROMs live in `/var/home/gamebox/Emulation/ROMs/{gba,n64,ps2,wii}`, BIOS files in
  `/var/home/gamebox/Emulation/BIOS` (PS2 needs your own dump)
- At every login, the `20-emulation` startup script (run by couchpotato-setup with
  visible progress) grants RetroArch and PCSX2 access to the selected ROM folder and
  USB (`/run/media`) paths and runs `gamebox-rom-scan.py`, which regenerates Steam
  non-Steam shortcuts from the ROM folders. New ROMs appear in Big Picture on the next
  login; shortcuts not tagged `gamebox` are preserved, and playtime/custom icons of
  managed shortcuts survive rescans. A backup of the previous `shortcuts.vdf` is kept
  as `shortcuts.vdf.gamebox-bak`.
- Cores are baked into the image at build time: `files/scripts/fetch-retroarch-cores.sh`
  downloads mGBA and Mupen64Plus-Next from the libretro buildbot (nightly builds, so
  core versions float with image rebuilds) into `/usr/share/gamebox/retroarch/cores`.
  On login, the `20-emulation` startup script copies them into RetroArch's user core
  directory only when missing — no manual core download needed. To refresh a core, delete it
  from `~/.var/app/org.libretro.RetroArch/config/retroarch/cores` and log in again.
  ROMs whose core is still missing are skipped with a warning on the console log.
- Launch commands per system are configured in
  `/usr/share/gamebox/rom-systems.json`; copy it to `/etc/gamebox/rom-systems.json`
  to override. Automatic box art is not included yet.
- Run `gamebox-rom-scan.py --self-test` to verify the generator end to end.

## Development and tests

- Run the regression suite with `python3 -m unittest discover -s tests -v`. It covers
  script discovery/overlay, the JSON status protocol, failure and handoff behavior,
  config storage, folder browsing, VDF round-trips and merging, the Steam appid
  algorithm (checked against Steam ROM Manager's test vector), missing cores, and
  theme drawing/scaling. `.github/workflows/tests.yml` runs it on every push and PR.
- Shared JSON loading and atomic writes live in `files/system/usr/share/gamebox/gamebox_json.py`.
  Scripts resolve shared files relative to their own location, so self-tests and the
  screenshot command also work directly from a git checkout. `GAMEBOX_SHARED_DIR`,
  `COUCHPOTATO_THEME`, and `GAMEBOX_ROM_CONFIG` remain available as overrides.

## Installation

On an existing Fedora Atomic system:

```bash
bootc switch ghcr.io/creanimo/gamebox:latest
systemctl reboot
```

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
- [x] Unit tests and CI workflow for startup, scanner, and theme behavior
- [ ] USB ROM import
- [ ] First-run screens (Wi-Fi, Wiimote pairing) and more startup scripts
- [ ] Automatic updates, rollback checks

## Verification

Images are built by the BlueBuild GitHub Action on every push, PR and daily at
06:00 UTC.

Images are signed with [Sigstore cosign](https://www.sigstore.dev/). The private
key lives in the `SIGNING_SECRET` Actions secret (never committed); the public
key is committed as `cosign.pub` in the repo root.

Verify an image:

```bash
cosign verify --key cosign.pub ghcr.io/creanimo/gamebox:latest
```
