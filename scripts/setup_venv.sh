#!/bin/sh
# Launcher macOS/Linux — instala .venv + deps + e2e y activa el venv si se usa source.
#
#   source scripts/setup_venv.sh     # recomendado (deja el venv activo)
#   sh scripts/setup_venv.sh         # solo instala (hay que activar a mano)

log() { printf '%s\n' "[setup] · $*"; }
ok() { printf '%s\n' "[setup] ✓ $*"; }
err() { printf '%s\n' "[setup] ✗ $*" >&2; }

# --- Resolver ruta del script (TOP LEVEL: no poner %x dentro de una función) ---
if [ -n "${ZSH_VERSION:-}" ]; then
  # shellcheck disable=SC2296
  _SETUP_FILE="${(%):-%x}"
elif [ -n "${BASH_VERSION:-}" ] && [ -n "${BASH_SOURCE[0]:-}" ]; then
  _SETUP_FILE="${BASH_SOURCE[0]}"
else
  _SETUP_FILE="$0"
fi

# Una sola línea, sin CR
_SETUP_FILE=$(printf '%s' "$_SETUP_FILE" | tr -d '\r' | head -n 1)

# Expandir ~ al inicio
case "$_SETUP_FILE" in
  "~/"*) _SETUP_FILE="$HOME/${_SETUP_FILE#~/}" ;;
  "~") _SETUP_FILE="$HOME" ;;
esac

# Absolutizar si es relativa
case "$_SETUP_FILE" in
  /*) ;;
  *) _SETUP_FILE="$PWD/$_SETUP_FILE" ;;
esac

_SETUP_DIR=$(dirname -- "$_SETUP_FILE")
if ! ROOT=$(CDPATH= cd -- "$_SETUP_DIR/.." && pwd -P); then
  err "No se pudo resolver la raíz del repo desde: $_SETUP_FILE"
  return 1 2>/dev/null || exit 1
fi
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
    # Solo un intérprete para arrancar el motor. Python 3.12 lo instala setup_venv.py
    # (apt oficial en Ubuntu 24.04; PPA deadsnakes en 22.04 y 26.04).
    log "Instalando python3 del sistema para poder continuar…"
    if command -v sudo >/dev/null 2>&1; then
      sudo DEBIAN_FRONTEND=noninteractive apt-get update \
        && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3
    else
      DEBIAN_FRONTEND=noninteractive apt-get update \
        && DEBIAN_FRONTEND=noninteractive apt-get install -y python3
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
  err "Script resuelto como: $_SETUP_FILE"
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
