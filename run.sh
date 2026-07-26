#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
DEFAULT_VENV="$SCRIPT_DIR/.venv"
VENV_REQUEST="${SHANLING_CONTROL_VENV:-$DEFAULT_VENV}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
REQUIREMENTS="$SCRIPT_DIR/requirements.txt"
LAUNCHER_SCHEMA="2"
OWNER_ID="io.github.shanlingusbcontrol.ShanlingUSBControl"
RESET_VENV=0
SELF_TEST=0
CHECK_ONLY=0
APP_ARGS=()

# English is the portable build's default. Examples:
#   SHANLING_CONTROL_LANGUAGE=ru ./run.sh
#   ./run.sh --language system
export SHANLING_CONTROL_LANGUAGE="${SHANLING_CONTROL_LANGUAGE:-en}"
export PYTHONDONTWRITEBYTECODE=1

log() {
  printf '[Shanling USB Control] %s\n' "$*" >&2
}

warn() {
  printf '[Shanling USB Control] Warning: %s\n' "$*" >&2
}

fail() {
  printf '[Shanling USB Control] Error: %s\n' "$*" >&2
  exit 1
}

while (($#)); do
  case "$1" in
    --reset-venv)
      RESET_VENV=1
      ;;
    --self-test)
      SELF_TEST=1
      ;;
    --check)
      CHECK_ONLY=1
      ;;
    --language)
      (($# >= 2)) || fail "--language requires a language code or 'system'"
      export SHANLING_CONTROL_LANGUAGE="$2"
      shift
      ;;
    --language=*)
      export SHANLING_CONTROL_LANGUAGE="${1#*=}"
      ;;
    --)
      shift
      APP_ARGS+=("$@")
      break
      ;;
    *)
      APP_ARGS+=("$1")
      ;;
  esac
  shift
done

command -v "$PYTHON_BIN" >/dev/null 2>&1 \
  || fail "$PYTHON_BIN was not found. Install Python 3.10 or newer."
command -v sha256sum >/dev/null 2>&1 \
  || fail "sha256sum was not found. Install GNU coreutils."
[[ -f "$REQUIREMENTS" ]] || fail "requirements.txt is missing"

USER_HOME="${HOME:-$($PYTHON_BIN - <<'PY_HOME'
import os
import pwd
print(pwd.getpwuid(os.getuid()).pw_dir)
PY_HOME
)}"
[[ -n "$USER_HOME" ]] || fail "Could not determine the user home directory."

VENV_DIR="$($PYTHON_BIN - "$VENV_REQUEST" <<'PY_PATH'
import os
import sys
print(os.path.realpath(os.path.abspath(os.path.expanduser(sys.argv[1]))))
PY_PATH
)"
STAMP="$VENV_DIR/.shanling-venv-fingerprint"
OWNER_MARKER="$VENV_DIR/.shanling-control-owner"

if [[ -e "$VENV_DIR" && ! -d "$VENV_DIR" ]]; then
  fail "The virtual-environment path exists but is not a directory: $VENV_DIR"
fi

if ! "$PYTHON_BIN" - "$VENV_DIR" "$USER_HOME" "$SCRIPT_DIR" <<'PY_SAFE_PATH'
from pathlib import Path
import os
import sys

venv, home, project = (Path(value).resolve() for value in sys.argv[1:])
if venv == Path("/") or venv in {home, project}:
    raise SystemExit(1)
for protected in (home, project):
    try:
        protected.relative_to(venv)
    except ValueError:
        continue
    raise SystemExit(1)
PY_SAFE_PATH
then
  fail "Refusing unsafe virtual-environment path: $VENV_DIR"
fi

venv_owned() {
  [[ -f "$OWNER_MARKER" ]] && [[ "$(cat "$OWNER_MARKER" 2>/dev/null || true)" == "$OWNER_ID" ]]
}

mark_venv_owned() {
  mkdir -p -- "$VENV_DIR"
  printf '%s\n' "$OWNER_ID" > "$OWNER_MARKER"
}

safe_remove_venv() {
  [[ -e "$VENV_DIR" ]] || return 0
  if [[ "$VENV_DIR" != "$DEFAULT_VENV" ]] && ! venv_owned; then
    fail "Refusing to remove an unmarked custom directory: $VENV_DIR"
  fi
  rm -rf -- "$VENV_DIR"
}

# Adopt only the historical project-local .venv. A custom non-empty directory
# is never silently taken over or deleted.
if [[ -d "$VENV_DIR" ]] && ! venv_owned; then
  if [[ "$VENV_DIR" == "$DEFAULT_VENV" && -f "$VENV_DIR/pyvenv.cfg" ]]; then
    mark_venv_owned
  elif [[ -z "$(find "$VENV_DIR" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]]; then
    mark_venv_owned
  else
    fail "The requested venv directory is not owned by Shanling USB Control: $VENV_DIR"
  fi
fi

PYTHON_REAL="$($PYTHON_BIN -c 'import os,sys; print(os.path.realpath(sys.executable))')"
PYTHON_VERSION="$($PYTHON_BIN -c 'import sys; print(".".join(map(str, sys.version_info[:3])))')"
PYUSB_EXPECTED="$(sed -n 's/^PyUSB==\([^[:space:]\\]*\).*/\1/p' "$REQUIREMENTS" | head -n1)"
[[ -n "$PYUSB_EXPECTED" ]] || fail "Could not determine the pinned PyUSB version"

if ! "$PYTHON_BIN" - <<'PY_VERSION' >/dev/null; then
import sys
if sys.version_info < (3, 10):
    raise SystemExit(1)
PY_VERSION
  fail "Python $PYTHON_VERSION is too old; Python 3.10 or newer is required."
fi

REQ_HASH="$(sha256sum "$REQUIREMENTS" | awk '{print $1}')"
EXPECTED_FINGERPRINT="schema=$LAUNCHER_SCHEMA
python=$PYTHON_REAL
version=$PYTHON_VERSION
requirements=$REQ_HASH"

if ((RESET_VENV)); then
  log "Removing $VENV_DIR"
  safe_remove_venv
fi

CURRENT_FINGERPRINT="$(cat "$STAMP" 2>/dev/null || true)"
if [[ -e "$VENV_DIR" && ( ! -x "$VENV_DIR/bin/python" || "$CURRENT_FINGERPRINT" != "$EXPECTED_FINGERPRINT" ) ]]; then
  log "Recreating stale or incompatible virtual environment"
  safe_remove_venv
  CURRENT_FINGERPRINT=""
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  log "Creating local virtual environment in $VENV_DIR"
  mark_venv_owned
  "$PYTHON_BIN" -m venv --system-site-packages "$VENV_DIR" \
    || fail "Could not create .venv. On Fedora, install python3 and python3-pip, then run again."
  # venv creation may replace directory metadata but preserves normal files;
  # rewrite the marker so ownership remains explicit.
  mark_venv_owned
fi

VENV_PYTHON="$VENV_DIR/bin/python"

if ! "$VENV_PYTHON" -m pip --version >/dev/null 2>&1; then
  fail "pip is unavailable inside .venv. Install python3-pip and use --reset-venv."
fi

python_dependencies_ok() {
  "$VENV_PYTHON" - "$PYUSB_EXPECTED" "$VENV_DIR" <<'PY_DEPS' >/dev/null 2>&1
from importlib import metadata
from pathlib import Path
import os
import sys
import usb.core  # noqa: F401

expected = sys.argv[1]
venv = Path(sys.argv[2]).resolve()
distribution = metadata.distribution("pyusb")
location = Path(distribution.locate_file("")).resolve()
if metadata.version("pyusb") != expected:
    raise SystemExit(1)
try:
    common = Path(os.path.commonpath((str(location), str(venv))))
except ValueError:
    raise SystemExit(1)
if common != venv:
    # --system-site-packages must not make a host PyUSB installation satisfy
    # the project's local dependency requirement.
    raise SystemExit(1)
PY_DEPS
}

if [[ "$CURRENT_FINGERPRINT" != "$EXPECTED_FINGERPRINT" ]] || ! python_dependencies_ok; then
  log "Installing project-local Python dependencies into .venv"
  "$VENV_PYTHON" -m pip --isolated install \
      --quiet \
      --disable-pip-version-check \
      --no-input \
      --cache-dir "$VENV_DIR/.pip-cache" \
      --ignore-installed \
      --no-deps \
      --only-binary=:all: \
      --require-hashes \
      --requirement "$REQUIREMENTS" \
    || fail "Could not install Python dependencies. Check network access and pip output."
  python_dependencies_ok \
    || fail "The pinned PyUSB version was not installed inside this .venv."
  printf '%s\n' "$EXPECTED_FINGERPRINT" > "$STAMP"
fi

# PyGObject cannot be made reliably portable with a simple pip-only venv: it
# binds to the host's GTK, libadwaita and cairo libraries. The venv inherits
# those distro packages through --system-site-packages.
if ! "$VENV_PYTHON" - <<'PY_CHECK_GTK' >/dev/null 2>&1
import cairo  # noqa: F401
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk
if (Gtk.get_major_version(), Gtk.get_minor_version()) < (4, 12):
    raise RuntimeError("GTK 4.12 or newer is required")
if (Adw.get_major_version(), Adw.get_minor_version()) < (1, 6):
    raise RuntimeError("libadwaita 1.6 or newer is required")
PY_CHECK_GTK
then
  cat >&2 <<'GTK_ERROR'
[Shanling USB Control] GTK4/libadwaita Python bindings are missing or too old.

On Fedora, install the native runtime once:

  sudo dnf install -y python3-gobject python3-cairo gtk4 libadwaita

PyUSB and other pure-Python dependencies remain inside this project's .venv.
GTK_ERROR
  exit 1
fi

if ! "$VENV_PYTHON" - <<'PY_CHECK_USB' >/dev/null 2>&1
import usb.backend.libusb1
if usb.backend.libusb1.get_backend() is None:
    raise RuntimeError("libusb-1.0 backend was not found")
PY_CHECK_USB
then
  fail "PyUSB is installed, but libusb-1.0 is unavailable on the host."
fi

for optional_tool in pkexec setfacl; do
  if [[ ! -x "/usr/bin/$optional_tool" && ! -x "/bin/$optional_tool" ]]; then
    warn "$optional_tool is unavailable; one-click temporary USB authorization will be disabled."
  fi
done

if ((CHECK_ONLY)); then
  log "Running syntax and packaging checks"
  "$VENV_PYTHON" - "$SCRIPT_DIR" <<'PY_SYNTAX'
from pathlib import Path
import sys
root = Path(sys.argv[1])
for name in ("app_meta.py", "i18n.py", "device_model.py", "device_registry.py", "usb_access.py", "usb_transport.py", "drivers.py", "shanling_control.py"):
    path = root / name
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
PY_SYNTAX
  bash -n "$SCRIPT_DIR/run.sh" "$SCRIPT_DIR"/scripts/*.sh
fi

if ((SELF_TEST || CHECK_ONLY)); then
  log "Running self-tests"
  PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" \
    "$VENV_PYTHON" -m unittest discover -s "$SCRIPT_DIR/tests" -v \
    || fail "Self-tests failed"
  log "Runtime and self-tests are OK"
  exit 0
fi

exec "$VENV_PYTHON" "$SCRIPT_DIR/shanling_control.py" "${APP_ARGS[@]}"
