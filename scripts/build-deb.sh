#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
mkdir -p dist
VER="$(dpkg-parsechangelog -S Version)"
TARGET="dist/kali-ux_${VER}_all.deb"
rm -f "$TARGET"
BUILD_LOG="$(mktemp)"
set +e
dpkg-buildpackage -us -uc -b --no-check-builddeps >"$BUILD_LOG" 2>&1
BUILD_RC=$?
set -e
if [ "$BUILD_RC" -ne 0 ]; then
  if [ ! -f "$TARGET" ] || ! grep -q "dpkg-genbuildinfo: error" "$BUILD_LOG"; then
    cat "$BUILD_LOG"
    rm -f "$BUILD_LOG"
    exit "$BUILD_RC"
  fi
  echo "dpkg-buildpackage produced the package but could not write build metadata outside the workspace." >&2
fi
rm -f "$BUILD_LOG"
if [ -f "../kali-ux_${VER}_all.deb" ]; then
  mv "../kali-ux_${VER}_all.deb" "$TARGET"
elif [ ! -f "$TARGET" ]; then
  dpkg-deb --root-owner-group --build debian/kali-ux "$TARGET"
fi
(cd dist && sha256sum kali-ux_*.deb > SHA256SUMS.txt)
ls -lh dist/
