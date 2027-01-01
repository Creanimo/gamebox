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
- [ ] RetroArch Big Picture shortcuts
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
