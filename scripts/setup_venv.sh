#!/bin/sh
# Launcher macOS/Linux: busca python3/python/py (o lo instala) y delega en setup_venv.py.
set -eu

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
ENGINE="$ROOT/scripts/setup_venv.py"

info() { printf '%s\n' "[setup_venv] $*"; }
die() { printf '%s\n' "[setup_venv] ERROR: $*" >&2; exit 1; }

# Cualquier Python 3 sirve para arrancar el engine (incluso 3.9 del sistema).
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
  info "No hay ningún Python usable en PATH. Intentando instalar Python 3.12+..."
  if command -v brew >/dev/null 2>&1; then
    info "Usando Homebrew: brew install python@3.12"
    brew install python@3.12
    return $?
  fi
  if command -v port >/dev/null 2>&1 || [ -x /opt/local/bin/port ]; then
    PORT_BIN="$(command -v port 2>/dev/null || echo /opt/local/bin/port)"
    info "Usando MacPorts: port install python312"
    if command -v sudo >/dev/null 2>&1; then
      sudo "$PORT_BIN" install python312
    else
      "$PORT_BIN" install python312
    fi
    return $?
  fi
  if command -v apt-get >/dev/null 2>&1; then
    info "Usando apt: python3.12"
    if command -v sudo >/dev/null 2>&1; then
      sudo apt-get update
      sudo apt-get install -y python3.12 python3.12-venv python3.12-dev
    else
      apt-get update
      apt-get install -y python3.12 python3.12-venv python3.12-dev
    fi
    return $?
  fi
  die "No se pudo instalar Python automáticamente. Instálalo desde https://www.python.org/downloads/ y reintenta."
}

run_engine() {
  bootstrap="$1"
  if [ "$bootstrap" = py ]; then
    info "Arrancando engine con: py -3 $ENGINE"
    exec py -3 "$ENGINE"
  fi
  info "Arrancando engine con: $bootstrap $ENGINE"
  exec "$bootstrap" "$ENGINE"
}

[ -f "$ENGINE" ] || die "No se encontró $ENGINE"

BOOTSTRAP="$(find_bootstrap_python || true)"
if [ -z "${BOOTSTRAP:-}" ]; then
  install_python || die "Falló la instalación de Python."
  BOOTSTRAP="$(find_bootstrap_python || true)"
  [ -n "${BOOTSTRAP:-}" ] || die "Python se instaló, pero no está visible. Cierra y abre la terminal, luego reintenta."
fi

run_engine "$BOOTSTRAP"
