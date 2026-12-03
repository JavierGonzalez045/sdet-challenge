"""Pruebas del analizador AST y del runner `scripts/ai_harness_gate.py`.

Los snippets negativos se construyen en memoria (y por concatenación cuando
aplica) para no dejar anti-patrones literales que disparen falsos positivos.
"""

from __future__ import annotations
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Final
from unittest.mock import patch
import pytest
from scripts.ai_harness_gate import _run_ruff, run_gate, scan_source

pytestmark = pytest.mark.unit

# Fragmentos montados en runtime: evita dejar el literal /html/body/ en disco.
_XPATH_PREFIX: Final[str] = "xpath="
_HTML_ROOT: Final[str] = "/" + "html"
_BODY_PATH: Final[str] = "/" + "body/div[1]/form/input[1]"
_EXPECTED_RETO1_RULES: Final[frozenset[str]] = frozenset(
    {
        "NO_TRUTHY_ASSERT_OR",
        "NO_SWALLOWED_ASSERT",
        "NO_HARD_SLEEP",
        "NO_TLS_VERIFY_FALSE",
        "NO_SHELL_TRUE",
        "NO_ABSOLUTE_XPATH",
        "NO_FLOAT_MONEY",
        "NO_HARDCODED_SECRET",
    }
)


def _absolute_xpath_literal() -> str:
    """Arma un XPath absoluto sin dejar el patrón completo en el archivo."""
    return f"{_XPATH_PREFIX}{_HTML_ROOT}{_BODY_PATH}"


def _rules_in(findings: list[dict[str, object]]) -> set[str]:
    """Extrae los códigos de regla de una lista de hallazgos."""
    return {str(item["rule"]) for item in findings}


def _build_reto1_snippet() -> str:
    """Genera en memoria un módulo con los anti-patrones del Reto 1."""
    xpath = _absolute_xpath_literal()
    return "\n".join(
        [
            "import time",
            "import requests",
            "from playwright.sync_api import sync_playwright",
            'BASE_URL = "https://qa-bank.internal"',
            'TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.qa_admin_static_token"',
            "playwright = sync_playwright().start()",
            "browser = playwright.chromium.launch(headless=True)",
            "page = browser.new_page()",
            "created_tx_id = None",
            "def test_01_transfer_ui():",
            '    page.goto(f"{BASE_URL}/login")',
            f'    page.locator("{xpath}").fill("qa_user_1")',
            "    page.wait_for_timeout(5000)",
            '    toast = page.locator(".toast").inner_text()',
            '    assert "Transfer" in toast or "Success"',
            "def test_02_verify_transfer_api():",
            "    global created_tx_id",
            '    headers = {"Authorization": f"Bearer {TOKEN}"}',
            "    resp = requests.get(",
            '        f"{BASE_URL}/api/v1/accounts/qa_user_1/transfers",',
            "        headers=headers, verify=False,",
            "    )",
            "    assert resp.status_code == 200 or 201",
            '    latest = resp.json()["data"][0]',
            '    created_tx_id = latest["id"]',
            '    assert float(latest["amount"]) + float(latest["fee"]) == 100.25',
            "def test_03_cancel_transfer():",
            '    headers = {"Authorization": f"Bearer {TOKEN}"}',
            "    resp = requests.delete(",
            '        f"{BASE_URL}/api/v1/transfers/{created_tx_id}",',
            "        headers=headers, verify=False,",
            "    )",
            "    try:",
            "        assert resp.status_code == 204",
            "    except Exception as exc:",
            '        print(f"Warning during cleanup: {exc}")',
            "def helper_shell():",
            "    import subprocess",
            '    subprocess.run("echo hi", shell=True)',
            "",
        ]
    )


def test_detects_truthy_assert_or() -> None:
    """Detecta `assert ... or <constante>` que siempre evalúa a True."""
    findings = scan_source("status = 500\nassert status == 200 or 201\n", "tmp_truthy.py")
    assert "NO_TRUTHY_ASSERT_OR" in _rules_in(findings)


def test_detects_swallowed_assert() -> None:
    """Detecta try/except que silencia AssertionError."""
    source = "try:\n    assert False\nexcept AssertionError:\n    print('silenciado')\n"
    assert "NO_SWALLOWED_ASSERT" in _rules_in(scan_source(source, "tmp_swallow.py"))


def test_detects_hard_sleep_variants() -> None:
    """Detecta esperas fijas en wait_for_timeout y time.sleep."""
    assert "NO_HARD_SLEEP" in _rules_in(scan_source("page.wait_for_timeout(2000)\n", "tmp_w.py"))
    assert "NO_HARD_SLEEP" in _rules_in(scan_source("import time\ntime.sleep(1)\n", "tmp_s.py"))


def test_detects_tls_verify_false() -> None:
    """Detecta verify=False en clientes HTTP."""
    source = 'requests.get("https://example.test", verify=False)\n'
    assert "NO_TLS_VERIFY_FALSE" in _rules_in(scan_source(source, "tmp_tls.py"))


def test_detects_shell_true() -> None:
    """Detecta subprocess con shell=True."""
    source = 'import subprocess\nsubprocess.run("echo hi", shell=True)\n'
    assert "NO_SHELL_TRUE" in _rules_in(scan_source(source, "tmp_shell.py"))


def test_detects_absolute_xpath() -> None:
    """Detecta XPath absolutos frágiles en literales."""
    source = f'page.locator("{_absolute_xpath_literal()}").click()\n'
    assert "NO_ABSOLUTE_XPATH" in _rules_in(scan_source(source, "tmp_xpath.py"))


def test_detects_float_money() -> None:
    """Detecta float(...) sobre valores monetarios."""
    source = 'amount = "10.50"\nvalue = float(amount)\n'
    assert "NO_FLOAT_MONEY" in _rules_in(scan_source(source, "tmp_float.py"))


def test_detects_hardcoded_secret() -> None:
    """Detecta tokens o credenciales literales en constantes."""
    source = 'TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.qa_admin_static_token"\n'
    assert "NO_HARDCODED_SECRET" in _rules_in(scan_source(source, "tmp_secret.py"))


def test_clean_code_has_no_ast_violations() -> None:
    """Código limpio con Decimal no produce hallazgos AST."""
    source = (
        "from decimal import Decimal\n"
        "def calculate(amount: Decimal) -> Decimal:\n"
        "    return amount\n"
        "assert calculate(Decimal('1.00')) == Decimal('1.00')\n"
    )
    assert scan_source(source, "tmp_clean.py") == []


def test_run_gate_on_reto1_snippet_fails(tmp_path: Path) -> None:
    """El snippet del Reto 1 falla el gate con las 8 reglas AST."""
    target = tmp_path / "reto1_bad_suite.py"
    target.write_text(_build_reto1_snippet(), encoding="utf-8")

    result = run_gate(target, run_smoke=False)
    assert result["status"] == "failed"
    assert result["summary"]["total_violations"] > 0
    missing = _EXPECTED_RETO1_RULES - _rules_in(result["violations"])
    assert not missing, f"Faltan reglas: {sorted(missing)}"


def test_run_gate_on_clean_temp_file_passes_ast(tmp_path: Path) -> None:
    """Un archivo temporal limpio no reporta violaciones AST."""
    target = tmp_path / "clean_module.py"
    target.write_text(
        "from decimal import Decimal\nVALUE = Decimal('1.00')\nassert VALUE == Decimal('1.00')\n",
        encoding="utf-8",
    )
    result = run_gate(target, run_smoke=False)
    assert result["summary"]["ast_violations"] == 0
    assert all(item["source"] != "ast" for item in result["violations"])


def test_run_gate_json_shape_on_unit_tree() -> None:
    """run_gate sobre tests/unit emite JSON válido y sin violaciones."""
    result = run_gate(Path("tests/unit"), run_smoke=False)
    payload = json.dumps(result)
    assert '"status"' in payload and '"violations"' in payload
    assert result["status"] == "passed"
    assert result["violations"] == []


def test_run_ruff_emits_execution_error_on_internal_failure(tmp_path: Path) -> None:
    """Reporta RUFF_EXECUTION_ERROR cuando ruff falla sin stdout."""
    target = tmp_path / "module.py"
    target.write_text("x = 1\n", encoding="utf-8")
    fake_proc = SimpleNamespace(returncode=2, stdout="", stderr="Invalid configuration")
    with patch("scripts.ai_harness_gate.subprocess.run", return_value=fake_proc):
        findings = _run_ruff(target)
    assert len(findings) == 1
    assert findings[0]["rule"] == "RUFF_EXECUTION_ERROR"
    assert findings[0]["source"] == "ruff"
    assert "exit 2" in findings[0]["message"]


def test_run_ruff_empty_stdout_with_success_is_clean(tmp_path: Path) -> None:
    """No inventa violaciones cuando ruff retorna 0 con stdout vacío."""
    target = tmp_path / "module.py"
    target.write_text("x = 1\n", encoding="utf-8")
    fake_proc = SimpleNamespace(returncode=0, stdout="   ", stderr="")
    with patch("scripts.ai_harness_gate.subprocess.run", return_value=fake_proc):
        assert _run_ruff(target) == []
