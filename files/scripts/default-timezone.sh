#!/usr/bin/env bash
set -oue pipefail

timezone="${GAMEBOX_TIMEZONE:-Europe/Berlin}"
target="${GAMEBOX_LOCALTIME_TARGET:-/etc/localtime}"

ln -sf "/usr/share/zoneinfo/$timezone" "$target"
