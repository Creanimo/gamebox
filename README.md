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

## Installation

On an existing Fedora Atomic system:

```bash
bootc switch ghcr.io/creanimo/gamebox:latest
systemctl reboot
```

## Roadmap

- [x] Scaffold: recipe, build workflow, core flatpaks
- [ ] Core couch config: `gamebox` user, SDDM autologin, boot-to-Big-Picture
- [ ] USB automount polish, AntiMicroX profile, non-Steam shortcuts
- [ ] RetroArch Big Picture shortcuts
- [ ] Automatic updates, rollback checks, signed images

## Verification

Images are built by the BlueBuild GitHub Action on every push, PR and daily at
06:00 UTC.

Builds are currently **unsigned**: the workflow sets `BB_BUILD_NO_SIGN: "true"`
because no signing key is configured yet. To enable signed images later:

1. Generate a cosign key pair (`cosign generate-key-pair`) on a trusted machine.
2. Commit the resulting `cosign.pub` to the repo root.
3. Add the private key as an Actions secret named `SIGNING_SECRET`
   (Settings -> Secrets and variables -> Actions).
4. Remove the `BB_BUILD_NO_SIGN` override from `.github/workflows/build.yml`.
