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

## Emulation

- **GBA / N64:** RetroArch flatpak with the mGBA and Mupen64Plus-Next cores
- **PS2:** PCSX2 flatpak (`net.pcsx2.PCSX2`)
- **Wii / GameCube:** native `dolphin-emu` from the official Fedora repos, so real
  Wiimotes work without flatpak sandbox limitations
- ROMs live in `/var/home/gamebox/Emulation/ROMs/{gba,n64,ps2,wii}`, BIOS files in
  `/var/home/gamebox/Emulation/BIOS` (PS2 needs your own dump)
- At every login, before Steam starts, `gamebox-emulation-prep` grants RetroArch and
  PCSX2 access to the ROM and USB (`/run/media`) paths and runs `gamebox-rom-scan.py`,
  which regenerates Steam non-Steam shortcuts from the ROM folders. New ROMs appear in
  Big Picture on the next login; shortcuts not tagged `gamebox` are preserved, and
  playtime/custom icons of managed shortcuts survive rescans. A backup of the previous
  `shortcuts.vdf` is kept as `shortcuts.vdf.gamebox-bak`.
- Cores are baked into the image at build time: `files/scripts/fetch-retroarch-cores.sh`
  downloads mGBA and Mupen64Plus-Next from the libretro buildbot (nightly builds, so
  core versions float with image rebuilds) into `/usr/share/gamebox/retroarch/cores`.
  On login, `gamebox-emulation-prep` copies them into RetroArch's user core directory
  only when missing — no manual core download needed. To refresh a core, delete it
  from `~/.var/app/org.libretro.RetroArch/config/retroarch/cores` and log in again.
  ROMs whose core is still missing are skipped with a warning on the console log.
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

## Roadmap

- [x] Scaffold: recipe, build workflow, core flatpaks
- [x] Core couch config: `gamebox` user, SDDM autologin, boot-to-Big-Picture
- [ ] USB automount polish, AntiMicroX profile, non-Steam shortcuts
- [x] Emulation foundation: GBA/N64 (RetroArch), PS2 (PCSX2), Wii (native Dolphin), boot-time ROM scan
- [ ] Box art automation, save/shader polish, Wiimote validation on hardware
- [x] Signed images (cosign)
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
