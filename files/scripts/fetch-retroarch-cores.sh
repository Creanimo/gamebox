#!/usr/bin/env bash
set -oue pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/../.." && pwd)"
core_dir="${GAMEBOX_CORE_DIR:-$repo_root/files/system/usr/share/gamebox/retroarch/cores}"
manifest="${GAMEBOX_CORE_MANIFEST:-$repo_root/files/system/usr/share/gamebox/cores-manifest.json}"
base_url="${GAMEBOX_CORE_BASE_URL:-https://buildbot.libretro.com/nightly/linux/x86_64/latest}"
raw_base="${GAMEBOX_CORE_RAW_BASE:-https://raw.githubusercontent.com/Creanimo/gamebox/main/files/system/usr/share/gamebox/retroarch/cores}"
cores=(mgba_libretro mupen64plus_next_libretro)
version="$(date -u +%Y-%m-%d)"

for cmd in curl python3; do
  if ! command -v "$cmd" > /dev/null; then
    echo "fetch-retroarch-cores: $cmd is required" >&2
    exit 1
  fi
done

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

python3 - "$core_dir" "$manifest" "$raw_base" "$version" "${cores[@]}" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

core_dir = Path(sys.argv[1])
manifest = Path(sys.argv[2])
raw_base, version = sys.argv[3], sys.argv[4]
entries = []
for name in sys.argv[5:]:
    filename = f"{name}.so"
    data = (core_dir / filename).read_bytes()
    entries.append({
        "file": filename,
        "version": version,
        "sha256": hashlib.sha256(data).hexdigest(),
        "url": f"{raw_base}/{filename}",
    })
manifest.write_text(json.dumps({"cores": entries}, indent=2) + "\n")
print(f"fetch-retroarch-cores: updated {manifest} and {len(entries)} cores in {core_dir}")
PY
