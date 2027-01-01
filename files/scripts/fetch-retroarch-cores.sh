#!/usr/bin/env bash
set -oue pipefail

core_dir="${GAMEBOX_CORE_DIR:-/usr/share/gamebox/retroarch/cores}"
base_url="${GAMEBOX_CORE_BASE_URL:-https://buildbot.libretro.com/nightly/linux/x86_64/latest}"
cores=(mgba_libretro mupen64plus_next_libretro)

if ! command -v python3 > /dev/null; then
  dnf install -y python3-core
fi

mkdir -p "$core_dir"
for core in "${cores[@]}"; do
  archive="$core_dir/$core.so.zip"
  curl -fL --retry 3 --retry-delay 5 -o "$archive" "$base_url/$core.so.zip"
  python3 - "$archive" "$core_dir" <<'PY'
import sys
import zipfile

archive, dest = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(archive) as z:
    z.extractall(dest)
PY
  rm -f "$archive"
done
