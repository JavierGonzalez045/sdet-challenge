#!/bin/sh
# Launcher macOS/Linux.
# Recomendado (activa .venv al terminar):
#   source scripts/setup_venv.sh
# Alternativa (no activa la shell padre):
#   sh scripts/setup_venv.sh
set -eu

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
ENGINE="$ROOT/scripts/setup_venv.py"

log() { printf '%s\n' "[setup] · $*"; }
ok() { printf '%s\n' "[setup] ✓ $*"; }
err() { printf '%s\n' "[setup] ✗ $*" >&2; }

# Detecta si el script fue sourced (bash/zsh) para poder activar el venv.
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
  export SETUP_ACTIVATE=0
  if is_sourced; then
    export SETUP_ACTIVATE=1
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
  err "No se encontró .venv/bin/activate"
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
  log "Para activar el venv en esta terminal: source scripts/setup_venv.sh"
  log "O manualmente: source .venv/bin/activate"
  return 0
}

[ -f "$ENGINE" ] || {
  err "No se encontró $ENGINE"
  return 1 2>/dev/null || exit 1
}

BOOTSTRAP="$(find_bootstrap_python || true)"
if [ -z "${BOOTSTRAP:-}" ]; then
  install_python || {
    return 1 2>/dev/null || exit 1
  }
  BOOTSTRAP="$(find_bootstrap_python || true)"
  [ -n "${BOOTSTRAP:-}" ] || {
    err "Python instalado, pero no visible en PATH. Reabre la terminal."
    return 1 2>/dev/null || exit 1
  }
fi

run_engine "$BOOTSTRAP"
STATUS=$?
finish "$STATUS"
STATUS=$?
# Si fue sourced, return; si fue ejecutado, exit.
return "$STATUS" 2>/dev/null || exit "$STATUS"
