#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"

language="${1:-}"
if [[ -z "$language" ]]; then
  echo "Usage: $0 LANGUAGE_CODE" >&2
  echo "Example: $0 de" >&2
  exit 2
fi
if [[ ! "$language" =~ ^[A-Za-z][A-Za-z0-9_.@-]*$ ]]; then
  echo "Invalid language code: $language" >&2
  exit 2
fi

catalog="po/$language.po"
if [[ -e "$catalog" ]]; then
  echo "$catalog already exists" >&2
  exit 1
fi
[[ -f po/shanling-usb-control.pot ]] || {
  echo 'po/shanling-usb-control.pot is missing; run scripts/update-pot.sh first.' >&2
  exit 1
}

if command -v msginit >/dev/null 2>&1; then
  msginit \
    --no-translator \
    --locale="$language" \
    --input=po/shanling-usb-control.pot \
    --output-file="$catalog"
elif command -v pybabel >/dev/null 2>&1; then
  pybabel init -i po/shanling-usb-control.pot -o "$catalog" -l "$language"
elif "$PYTHON_BIN" -c 'import babel' >/dev/null 2>&1; then
  "$PYTHON_BIN" -m babel.messages.frontend init \
    -i po/shanling-usb-control.pot \
    -o "$catalog" \
    -l "$language"
else
  echo 'Install gettext or Babel to create a translation.' >&2
  exit 1
fi

echo "Created $catalog"
echo "Translate msgstr entries, then run scripts/compile-translations.sh"
