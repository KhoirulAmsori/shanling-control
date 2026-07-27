#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"
VERSION="$($PYTHON_BIN -c 'from shanling_control import APP_VERSION; print(APP_VERSION)')"
"$PYTHON_BIN" scripts/update-catalog-markers.py
SOURCES=(shanling_control/app.py shanling_control/translation_catalog.py shanling_control/usb_transport.py shanling_control/device_registry.py shanling_control/device_model.py shanling_control/usb_access.py shanling_control/i18n.py)

if command -v xgettext >/dev/null 2>&1; then
  xgettext \
    --language=Python \
    --from-code=UTF-8 \
    --keyword=_ \
    --package-name='Shanling Control' \
    --package-version="$VERSION" \
    --copyright-holder='Shanling Control contributors' \
    --msgid-bugs-address='https://github.com/pryid/shanling-control/issues' \
    --output=po/shanling-control.pot \
    "${SOURCES[@]}"

  # xgettext writes its own boilerplate title and a translator placeholder;
  # replace them so the committed template reads as this project's file.
  sed -i \
    -e '1s|.*|# Translation template for Shanling Control.|' \
    -e '/^# FIRST AUTHOR <EMAIL@ADDRESS>, YEAR\.$/d' \
    po/shanling-control.pot

  if command -v msgmerge >/dev/null 2>&1; then
    for catalog in po/*.po; do
      [[ -e "$catalog" ]] || continue
      msgmerge --update --backup=none "$catalog" po/shanling-control.pot
    done
  fi
elif command -v pybabel >/dev/null 2>&1 || "$PYTHON_BIN" -c 'import babel' >/dev/null 2>&1; then
  if command -v pybabel >/dev/null 2>&1; then
    BABEL=(pybabel)
  else
    BABEL=("$PYTHON_BIN" -m babel.messages.frontend)
  fi
  "${BABEL[@]}" extract \
    -F babel.cfg \
    -k _ \
    --project='Shanling Control' \
    --version="$VERSION" \
    --copyright-holder='Shanling Control contributors' \
    --msgid-bugs-address='https://github.com/pryid/shanling-control/issues' \
    -o po/shanling-control.pot \
    "${SOURCES[@]}"
  for catalog in po/*.po; do
    [[ -e "$catalog" ]] || continue
    "${BABEL[@]}" update \
      -i po/shanling-control.pot \
      -o "$catalog" \
      -l "$(basename "$catalog" .po)"
  done
else
  echo 'Install gettext or Babel to update translations.' >&2
  echo 'Fedora: sudo dnf install gettext' >&2
  exit 1
fi
