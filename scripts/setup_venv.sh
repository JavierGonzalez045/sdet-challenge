#!/bin/sh
# Launcher macOS/Linux.
# Recomendado (activa .venv al terminar):
#   source scripts/setup_venv.sh
# Alternativa (no activa la shell padre):
#   sh scripts/setup_venv.sh

# No usamos `set -e` aquí: el script se puede sourcer y un fallo parcial
# no debe tumbar la shell interactiva del usuario.

log() { printf '%s\n' "[setup] · $*"; }
ok() { printf '%s\n' "[setup] ✓ $*"; }
err() { printf '%s\n' "[setup] ✗ $*" >&2; }

# Ruta absoluta del propio script (válida con source en zsh/bash y con sh).
_script_path() {
  if [ -n "${ZSH_VERSION:-}" ]; then
    # zsh: %x = archivo actual al hacer source (no uses $0)
    # shellcheck disable=SC2296
    printf '%s\n' "${(%):-%x}"
    return 0
  fi
  if [ -n "${BASH_VERSION:-}" ] && [ -n "${BASH_SOURCE[0]:-}" ]; then
    printf '%s\n' "${BASH_SOURCE[0]}"
    return 0
  fi
  printf '%s\n' "$0"
}

_SCRIPT="$(_script_path)"
_SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$_SCRIPT")" && pwd -P)"
ROOT="$(CDPATH= cd -- "$_SCRIPT_DIR/.." && pwd -P)"
ENGINE="$ROOT/scripts/setup_venv.py"

is_sourced() {
  if [ -n "${ZSH_VERSION:-}" ]; then
    case ${ZSH_EVAL_CONTEXT:-} in *:file:*) return 0 ;; esac
    return 1
  fi
  if [ -n "${BASH_VERSION:-}" ]; then
    # shellcheck disable=SC3028,SC3054
    [ "${BASH_SOURCE[0]}" != "$0" ]
    return $?
  fi
  return 1
}

find_bootstrap_python() {
  for candidate in python3 python py; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if [ "$candidate" = py ]; then
        printf '%s\n' "py"
      else
        printf '%s\n' "$candidate"
      fi
      return 0
    fi
  done
  for path in \
    /opt/local/bin/python3.14 \
    /opt/local/bin/python3.13 \
    /opt/local/bin/python3.12 \
    /opt/local/bin/python3 \
    /opt/homebrew/bin/python3.14 \
    /opt/homebrew/bin/python3.13 \
    /opt/homebrew/bin/python3.12 \
    /opt/homebrew/bin/python3 \
    /usr/local/bin/python3.14 \
    /usr/local/bin/python3.13 \
    /usr/local/bin/python3.12 \
    /usr/local/bin/python3
  do
    if [ -x "$path" ]; then
      printf '%s\n' "$path"
      return 0
    fi
  done
  return 1
}

install_python() {
  log "No hay Python usable. Intentando instalar 3.12+…"
  if command -v brew >/dev/null 2>&1; then
    brew install python@3.12
    return $?
  fi
  if command -v port >/dev/null 2>&1 || [ -x /opt/local/bin/port ]; then
    PORT_BIN="$(command -v port 2>/dev/null || echo /opt/local/bin/port)"
    if command -v sudo >/dev/null 2>&1; then
      sudo "$PORT_BIN" install python312
    else
      "$PORT_BIN" install python312
    fi
    return $?
  fi
  if command -v apt-get >/dev/null 2>&1; then
    if command -v sudo >/dev/null 2>&1; then
      sudo apt-get update
      sudo apt-get install -y python3.12 python3.12-venv python3.12-dev
    else
      apt-get update
      apt-get install -y python3.12 python3.12-venv python3.12-dev
    fi
    return $?
  fi
  err "No se pudo instalar Python. Instálalo desde https://www.python.org/downloads/"
  return 1
}

run_engine() {
  bootstrap="$1"
  if is_sourced; then
    export SETUP_ACTIVATE=1
  else
    export SETUP_ACTIVATE=0
  fi
  if [ "$bootstrap" = py ]; then
    py -3 "$ENGINE"
    return $?
  fi
  "$bootstrap" "$ENGINE"
  return $?
}

activate_venv() {
  if [ -f "$ROOT/.venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    . "$ROOT/.venv/bin/activate"
    ok "venv activo ($(command -v python))"
    return 0
  fi
  err "No se encontró $ROOT/.venv/bin/activate"
  return 1
}

finish() {
  code="$1"
  if [ "$code" -ne 0 ]; then
    return "$code"
  fi
  if is_sourced; then
    activate_venv
    return $?
  fi
  log "Para activar el venv: source scripts/setup_venv.sh"
  log "O: source .venv/bin/activate"
  return 0
}

if [ ! -f "$ENGINE" ]; then
  err "No se encontró el motor: $ENGINE"
  err "Script resuelto como: $_SCRIPT"
  return 1 2>/dev/null || exit 1
fi

BOOTSTRAP="$(find_bootstrap_python || true)"
if [ -z "${BOOTSTRAP:-}" ]; then
  install_python || {
    return 1 2>/dev/null || exit 1
  }
  BOOTSTRAP="$(find_bootstrap_python || true)"
  if [ -z "${BOOTSTRAP:-}" ]; then
    err "Python instalado, pero no visible en PATH. Reabre la terminal."
    return 1 2>/dev/null || exit 1
  fi
fi

run_engine "$BOOTSTRAP"
STATUS=$?
finish "$STATUS"
STATUS=$?
return "$STATUS" 2>/dev/null || exit "$STATUS"
