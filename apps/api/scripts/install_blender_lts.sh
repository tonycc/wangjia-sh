#!/usr/bin/env bash
# Install official Blender 4.5 LTS into apps/api/.tools/blender for RENDER-001.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOOLS="${ROOT}/.tools/blender"
VERSION="${BLENDER_LTS_VERSION:-4.5.11}"
ARCH="$(uname -m)"
case "${ARCH}" in
  arm64) PLATFORM="macos-arm64" ;;
  x86_64) PLATFORM="macos-x64" ;;
  *)
    echo "unsupported arch: ${ARCH}" >&2
    exit 1
    ;;
esac

URL="https://download.blender.org/release/Blender4.5/blender-${VERSION}-${PLATFORM}.dmg"
DMG_DIR="${TOOLS}/downloads"
DMG="${DMG_DIR}/blender-${VERSION}-${PLATFORM}.dmg"
APP_ROOT="${TOOLS}/${VERSION}"
BIN="${APP_ROOT}/Blender.app/Contents/MacOS/Blender"

mkdir -p "${DMG_DIR}"
if [[ ! -x "${BIN}" ]]; then
  if [[ ! -f "${DMG}" ]]; then
    echo "Downloading ${URL}"
    curl -L --fail -o "${DMG}.partial" "${URL}"
    mv "${DMG}.partial" "${DMG}"
  fi
  echo "Installing from ${DMG}"
  MOUNT="$(hdiutil attach "${DMG}" -nobrowse -readonly | awk 'END{print $NF}')"
  cleanup() { hdiutil detach "${MOUNT}" -quiet || true; }
  trap cleanup EXIT
  rm -rf "${APP_ROOT}"
  mkdir -p "${APP_ROOT}"
  ditto "${MOUNT}/Blender.app" "${APP_ROOT}/Blender.app"
  trap - EXIT
  cleanup
fi

# Clear quarantine if present (first-run Gatekeeper).
xattr -dr com.apple.quarantine "${APP_ROOT}/Blender.app" 2>/dev/null || true

if [[ ! -x "${BIN}" ]]; then
  echo "blender binary missing: ${BIN}" >&2
  exit 1
fi

echo "${BIN}" > "${TOOLS}/RENDER_SPIKE_BLENDER_BIN.txt"
echo "RENDER_SPIKE_BLENDER_BIN=${BIN}"
"${BIN}" --background --factory-startup --python-expr "import bpy; print('OK', bpy.app.version_string)"
