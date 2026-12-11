#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
mkdir -p dist
dpkg-buildpackage -us -uc -b --no-check-builddeps || true
if [ ! -f dist/kali-ux_*.deb ]; then
  dpkg-deb --root-owner-group --build debian/kali-ux dist/
fi
(cd dist && sha256sum kali-ux_*.deb > SHA256SUMS.txt)
ls -lh dist/
