#!/bin/bash
# Installs Longhand on a Mac with Apple Silicon. Run in Terminal:
#   curl -fsSL https://raw.githubusercontent.com/wittypen/longhand/main/docs/install.sh | bash
#
# It downloads the latest release into ~/Applications/Longhand and opens it. Files fetched this way are
# not marked as "downloaded from the internet", so macOS does not run its developer-certificate check.
set -euo pipefail

main() {
  local url="${LONGHAND_ZIP_URL:-https://github.com/wittypen/longhand/releases/latest/download/Longhand-mac-apple-silicon.zip}"
  local dir="${LONGHAND_DIR:-$HOME/Applications/Longhand}"

  if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo "This installer is for Macs with Apple Silicon (M1 or newer)."
    echo "For other computers see https://github.com/wittypen/longhand#readme"
    exit 1
  fi

  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  echo "Downloading Longhand..."
  curl -fL --progress-bar "$url" -o "$tmp/longhand.zip"
  unzip -q "$tmp/longhand.zip" -d "$tmp/app"
  chmod +x "$tmp/app/Longhand"
  mkdir -p "$dir"
  mv -f "$tmp/app/"* "$dir/"

  echo
  echo "Installed in $dir"
  echo "To open it again later, double-click Longhand in that folder."
  if [ -z "${LONGHAND_NO_OPEN:-}" ]; then
    open -R "$dir/Longhand"   # show it in Finder
    open "$dir/Longhand"      # start it
  fi
}

main
