#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
mkdir -p dist
VER="$(dpkg-parsechangelog -S Version)"
TARGET="dist/kali-ux_${VER}_all.deb"
dpkg-buildpackage -us -uc -b --no-check-builddeps || true
if [ -f "../kali-ux_${VER}_all.deb" ]; then
  mv "../kali-ux_${VER}_all.deb" "$TARGET"
elif [ ! -f "$TARGET" ]; then
  dpkg-deb --root-owner-group --build debian/kali-ux "$TARGET"
fi
(cd dist && sha256sum kali-ux_*.deb > SHA256SUMS.txt)
ls -lh dist/
