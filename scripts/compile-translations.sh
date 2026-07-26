#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"

for catalog in po/*.po; do
  [[ -e "$catalog" ]] || continue
  language="$(basename "$catalog" .po)"
  if [[ ! "$language" =~ ^[A-Za-z][A-Za-z0-9_.@-]*$ ]]; then
    echo "Skipping unsafe catalog name: $catalog" >&2
    exit 1
  fi
  output="locale/$language/LC_MESSAGES/shanling-usb-control.mo"
  mkdir -p "$(dirname "$output")"

  if command -v msgfmt >/dev/null 2>&1; then
    msgfmt --check --check-format --output-file="$output" "$catalog"
  elif command -v pybabel >/dev/null 2>&1; then
    pybabel compile -i "$catalog" -o "$output"
  elif "$PYTHON_BIN" -c 'import babel' >/dev/null 2>&1; then
    "$PYTHON_BIN" -m babel.messages.frontend compile \
      -i "$catalog" \
      -o "$output"
  else
    echo 'Install gettext or Babel to compile translations.' >&2
    echo 'Fedora: sudo dnf install gettext' >&2
    exit 1
  fi
  echo "Compiled $language -> $output"
done
