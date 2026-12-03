"""Parser de `apt-cache policy` usado al instalar Python 3.12 en Ubuntu/WSL."""

from __future__ import annotations
from pathlib import Path
from scripts.setup_venv import apt_candidate_version, first_existing_file, node_dir_marker

_JAMMY_MISSING = """
python3.12:
  Installed: (none)
  Candidate: (none)
  Version table:
"""

_JAMMY_PPA = """
python3.12:
  Installed: (none)
  Candidate: 3.12.16-1+jammy1
  Version table:
     3.12.16-1+jammy1 500
        500 https://ppa.launchpadcontent.net/deadsnakes/ppa/ubuntu jammy/main amd64 Packages
"""

_NOBLE_ARCHIVE = """
python3.12:
  Installed: 3.12.3-1ubuntu0.17
  Candidate: 3.12.3-1ubuntu0.17
  Version table:
"""


def test_ubuntu_2204_sin_ppa_no_tiene_candidato() -> None:
    """Ubuntu 22.04 deja Candidate en (none) hasta añadir deadsnakes."""
    assert apt_candidate_version(_JAMMY_MISSING) is None


def test_deadsnakes_en_jammy_publica_python_312() -> None:
    """El PPA de jammy es la fuente de Python 3.12 en WSL con Ubuntu 22.04."""
    assert apt_candidate_version(_JAMMY_PPA) == "3.12.16-1+jammy1"


def test_ubuntu_2404_usa_el_archivo_oficial() -> None:
    """Ubuntu 24.04 ya trae python3.12; no hace falta el PPA."""
    assert apt_candidate_version(_NOBLE_ARCHIVE) == "3.12.3-1ubuntu0.17"


def test_policy_vacio_no_tiene_candidato() -> None:
    """Una salida vacía no se interpreta como paquete instalable."""
    assert apt_candidate_version("") is None


def test_node_dir_marker_termina_en_lf_para_cmd() -> None:
    """CMD descarta la última línea de `set /p` si el archivo no acaba en LF."""
    text = node_dir_marker(r"C:\Program Files\nodejs\npm.cmd")
    assert text == "C:\\Program Files\\nodejs\n"


def test_first_existing_file_elige_el_primer_npm(tmp_path: Path) -> None:
    """Si npm no está en PATH, se usa el primer ejecutable que sí existe."""
    missing = tmp_path / "missing" / "npm.cmd"
    present = tmp_path / "nodejs" / "npm.cmd"
    present.parent.mkdir()
    present.write_text("", encoding="utf-8")
    assert first_existing_file([missing, present]) == str(present)
