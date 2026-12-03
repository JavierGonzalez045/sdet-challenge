"""AI Harness Gate: análisis AST extensible, ruff y verificación smoke en JSON puro.

Emite únicamente JSON válido por stdout y retorna exit code 0 si no hay
violaciones ni fallos de pruebas unitarias, o 1 en caso contrario.
"""

from __future__ import annotations
import ast
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

AstRule = Callable[[ast.AST, str], list[dict[str, Any]]]
AST_RULES: list[AstRule] = []

_IGNORED_DIRS = frozenset({
    ".venv",
    "__pycache__",
    ".git",
    ".ruff_cache",
    ".pytest_cache",
    ".mypy_cache",
    "reports",
    "docs",
    "data",
    "node_modules",
})
_MONEY_TOKENS = ("amount", "fee", "balance", "price", "total", "debit", "credit", "money", "cents")
_SECRET_NON_CRED_PARTS = frozenset({"TYPE", "HEADER", "PREFIX", "NAME", "FIELD", "KEY_NAME"})
_SAFE_TEST_PREFIXES = ("DEFAULT_TEST_", "MOCK_", "FAKE_", "EXAMPLE_")
_CREDENTIAL_VALUE_PREFIXES = ("eyJ", "sk-", "ghp_", "AKIA")
_ABS_XPATH_RE = re.compile(r"(?:xpath\s*=\s*)?/html(?:/body)?/", flags=re.IGNORECASE)
_SWALLOW_EXC_NAMES = frozenset({"AssertionError", "Exception", "BaseException"})


def register_ast_rule(rule_fn: AstRule) -> AstRule:
    """Registra una función detectora AST en AST_RULES.

    @param rule_fn: Función con firma (tree, file_path) -> lista de violaciones.
    @returns: La misma función sin alterar.
    """
    AST_RULES.append(rule_fn)
    return rule_fn


def _violation(
    *,
    file: str,
    line: int,
    rule: str,
    source: str,
    severity: str,
    message: str,
    suggestion: str,
) -> dict[str, Any]:
    """Construye un registro normalizado de violación.

    @param file: Ruta del archivo afectado.
    @param line: Número de línea 1-indexed.
    @param rule: Código de regla violada.
    @param source: Origen del hallazgo ('ast', 'ruff' o 'pytest').
    @param severity: Nivel ('CRITICAL', 'HIGH' o 'MEDIUM').
    @param message: Descripción del hallazgo.
    @param suggestion: Remediación accionable.
    @returns: Diccionario serializable en JSON.
    """
    return {
        "file": file,
        "line": line,
        "rule": rule,
        "source": source,
        "severity": severity,
        "message": message,
        "suggestion": suggestion,
    }


def _display_path(path: Path) -> str:
    """Formatea una ruta relativa al repositorio cuando es posible.

    @param path: Ruta de archivo o directorio.
    @returns: Ruta POSIX relativa o absoluta.
    """
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def _or_has_constant(expr: ast.expr) -> bool:
    """Indica si una operación booleana OR contiene algún literal constante.

    @param expr: Expresión de prueba dentro de un assert.
    @returns: True si algún operando de un OR es ast.Constant.
    """
    if not isinstance(expr, ast.BoolOp) or not isinstance(expr.op, ast.Or):
        return False
    return any(isinstance(v, ast.Constant) or _or_has_constant(v) for v in expr.values)


@register_ast_rule
def rule_no_truthy_assert_or(tree: ast.AST, file_path: str) -> list[dict[str, Any]]:
    """Detecta aserciones con 'or <constante>' que generan falsos positivos.

    @param tree: Árbol AST del archivo.
    @param file_path: Ruta mostrada en el reporte.
    @returns: Lista de violaciones NO_TRUTHY_ASSERT_OR.
    """
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) and _or_has_constant(node.test):
            findings.append(
                _violation(
                    file=file_path,
                    line=node.lineno,
                    rule="NO_TRUTHY_ASSERT_OR",
                    source="ast",
                    severity="CRITICAL",
                    message="Aserción con 'or <constante>' siempre evalúa a True.",
                    suggestion="Usa 'assert x in (200, 201)' o repite la condición explícita.",
                )
            )
    return findings


def _catches_assertion(handler: ast.ExceptHandler) -> bool:
    """Determina si un except captura AssertionError, Exception o bare except.

    @param handler: Nodo ExceptHandler.
    @returns: True si el handler puede silenciar un AssertionError.
    """
    if handler.type is None:
        return True
    if isinstance(handler.type, ast.Name):
        return handler.type.id in _SWALLOW_EXC_NAMES
    if isinstance(handler.type, ast.Tuple):
        return any(
            isinstance(elt, ast.Name) and elt.id in _SWALLOW_EXC_NAMES
            for elt in handler.type.elts
        )
    return False


def _handler_swallows_error(handler: ast.ExceptHandler) -> bool:
    """Determina si el cuerpo del except no relanza ni falla la prueba.

    @param handler: Nodo ExceptHandler.
    @returns: True si el handler silencia el fallo (pass, print o sin raise).
    """
    if not _catches_assertion(handler):
        return False
    return not any(isinstance(sub, ast.Raise) for sub in ast.walk(handler))


def _contains_assert(statements: list[ast.stmt]) -> bool:
    """Verifica si una lista de sentencias contiene al menos un ast.Assert.

    @param statements: Sentencias dentro del bloque try.
    @returns: True si existe algún assert.
    """
    return any(isinstance(sub, ast.Assert) for stmt in statements for sub in ast.walk(stmt))


@register_ast_rule
def rule_no_swallowed_assert(tree: ast.AST, file_path: str) -> list[dict[str, Any]]:
    """Detecta bloques try/except que silencian AssertionError.

    @param tree: Árbol AST del archivo.
    @param file_path: Ruta mostrada en el reporte.
    @returns: Lista de violaciones NO_SWALLOWED_ASSERT.
    """
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try) or not _contains_assert(node.body):
            continue
        for handler in node.handlers:
            if _handler_swallows_error(handler):
                findings.append(
                    _violation(
                        file=file_path,
                        line=handler.lineno,
                        rule="NO_SWALLOWED_ASSERT",
                        source="ast",
                        severity="CRITICAL",
                        message="Bloque try/except silencia un assert sin relanzar la excepción.",
                        suggestion="Elimina el try/except alrededor del assert o relanza el error.",
                    )
                )
    return findings


def _imported_time_sleep_names(tree: ast.AST) -> set[str]:
    """Recoge alias importados directamente desde time.sleep.

    @param tree: Árbol AST del archivo.
    @returns: Conjunto de nombres locales que apuntan a time.sleep.
    """
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "time":
            for alias in node.names:
                if alias.name == "sleep":
                    names.add(alias.asname or alias.name)
    return names


def _is_hard_sleep_call(node: ast.Call, sleep_names: set[str]) -> bool:
    """Indica si una llamada corresponde a wait_for_timeout o time.sleep.

    @param node: Nodo Call.
    @param sleep_names: Nombres importados de time.sleep.
    @returns: True si es una espera fija prohibida.
    """
    if isinstance(node.func, ast.Attribute):
        if node.func.attr == "wait_for_timeout":
            return True
        if node.func.attr == "sleep" and isinstance(node.func.value, ast.Name):
            return node.func.value.id == "time"
    return isinstance(node.func, ast.Name) and node.func.id in sleep_names


@register_ast_rule
def rule_no_hard_sleep(tree: ast.AST, file_path: str) -> list[dict[str, Any]]:
    """Detecta esperas fijas (wait_for_timeout y time.sleep).

    @param tree: Árbol AST del archivo.
    @param file_path: Ruta mostrada en el reporte.
    @returns: Lista de violaciones NO_HARD_SLEEP.
    """
    sleep_names = _imported_time_sleep_names(tree)
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_hard_sleep_call(node, sleep_names):
            findings.append(
                _violation(
                    file=file_path,
                    line=node.lineno,
                    rule="NO_HARD_SLEEP",
                    source="ast",
                    severity="HIGH",
                    message="Uso de espera fija (wait_for_timeout o time.sleep).",
                    suggestion="Usa auto-waiting de Playwright (expect(...).to_be_visible()).",
                )
            )
    return findings


def _keyword_bool_value(call: ast.Call, kw_name: str, expected: bool) -> bool:
    """Comprueba si una llamada incluye keyword kw_name=expected literal.

    @param call: Nodo ast.Call.
    @param kw_name: Nombre del argumento keyword.
    @param expected: Valor booleano buscado.
    @returns: True si coincide exactamente.
    """
    return any(
        kw.arg == kw_name and isinstance(kw.value, ast.Constant) and kw.value.value is expected
        for kw in call.keywords
    )


@register_ast_rule
def rule_no_tls_verify_false(tree: ast.AST, file_path: str) -> list[dict[str, Any]]:
    """Detecta desactivación de TLS con verify=False.

    @param tree: Árbol AST del archivo.
    @param file_path: Ruta mostrada en el reporte.
    @returns: Lista de violaciones NO_TLS_VERIFY_FALSE.
    """
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _keyword_bool_value(node, "verify", False):
            findings.append(
                _violation(
                    file=file_path,
                    line=node.lineno,
                    rule="NO_TLS_VERIFY_FALSE",
                    source="ast",
                    severity="CRITICAL",
                    message="Validación TLS deshabilitada con verify=False.",
                    suggestion="Elimina verify=False y utiliza validación TLS estándar.",
                )
            )
    return findings


@register_ast_rule
def rule_no_shell_true(tree: ast.AST, file_path: str) -> list[dict[str, Any]]:
    """Detecta ejecución de subprocesos con shell=True.

    @param tree: Árbol AST del archivo.
    @param file_path: Ruta mostrada en el reporte.
    @returns: Lista de violaciones NO_SHELL_TRUE.
    """
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _keyword_bool_value(node, "shell", True):
            findings.append(
                _violation(
                    file=file_path,
                    line=node.lineno,
                    rule="NO_SHELL_TRUE",
                    source="ast",
                    severity="CRITICAL",
                    message="Ejecución de subproceso con shell=True prohibida.",
                    suggestion="Pasa una lista de argumentos con shell=False.",
                )
            )
    return findings


@register_ast_rule
def rule_no_absolute_xpath(tree: ast.AST, file_path: str) -> list[dict[str, Any]]:
    """Detecta selectores XPath absolutos en literales de cadena.

    @param tree: Árbol AST del archivo.
    @param file_path: Ruta mostrada en el reporte.
    @returns: Lista de violaciones NO_ABSOLUTE_XPATH.
    """
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        is_xpath = (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _ABS_XPATH_RE.search(node.value) is not None
        )
        if is_xpath:
            findings.append(
                _violation(
                    file=file_path,
                    line=node.lineno,
                    rule="NO_ABSOLUTE_XPATH",
                    source="ast",
                    severity="HIGH",
                    message="Uso de XPath absoluto frágil en selector UI.",
                    suggestion="Usa get_by_test_id(), get_by_role() o get_by_label().",
                )
            )
    return findings


def _expr_references_money(expr: ast.AST) -> bool:
    """Determina si una expresión involucra identificadores o claves monetarias.

    @param expr: Subárbol AST dentro de una llamada a float(...).
    @returns: True si referencia amount, fee, balance, price, total u otros.
    """
    for sub in ast.walk(expr):
        text = ""
        if isinstance(sub, ast.Name):
            text = sub.id.lower()
        elif isinstance(sub, ast.Attribute):
            text = sub.attr.lower()
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            text = sub.value.lower()
        if text and any(token in text for token in _MONEY_TOKENS):
            return True
    return False


@register_ast_rule
def rule_no_float_money(tree: ast.AST, file_path: str) -> list[dict[str, Any]]:
    """Detecta llamadas float(...) sobre expresiones monetarias.

    @param tree: Árbol AST del archivo.
    @param file_path: Ruta mostrada en el reporte.
    @returns: Lista de violaciones NO_FLOAT_MONEY.
    """
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        is_money_float = (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "float"
            and any(_expr_references_money(arg) for arg in node.args)
        )
        if is_money_float:
            findings.append(
                _violation(
                    file=file_path,
                    line=node.lineno,
                    rule="NO_FLOAT_MONEY",
                    source="ast",
                    severity="HIGH",
                    message="Uso de float() en una expresión monetaria.",
                    suggestion="Utiliza Decimal y las funciones de app/money.py.",
                )
            )
    return findings


def _is_secret_var_name(name: str) -> bool:
    """Verifica si un nombre de variable representa una credencial o secreto.

    @param name: Identificador Python asignado.
    @returns: True si corresponde a TOKEN, SECRET, API_KEY o PASSWORD.
    """
    upper = name.upper()
    parts = [part for part in upper.split("_") if part]
    if not parts:
        return False
    if any(part in _SECRET_NON_CRED_PARTS for part in parts):
        return False
    if "SECRET" in parts or "PASSWORD" in parts or "PASSWD" in parts or "TOKEN" in parts:
        return True
    if "APIKEY" in parts:
        return True
    return any(parts[i] == "API" and parts[i + 1] == "KEY" for i in range(len(parts) - 1))


def _is_hardcoded_secret_assignment(name: str, value: ast.expr | None) -> bool:
    """Evalúa si una asignación guarda un secreto literal en código fuente.

    @param name: Nombre de variable destino.
    @param value: Expresión asignada.
    @returns: True si es una violación NO_HARDCODED_SECRET.
    """
    if not _is_secret_var_name(name):
        return False
    if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
        return False
    literal = value.value.strip()
    if not literal:
        return False
    if literal.startswith(_CREDENTIAL_VALUE_PREFIXES):
        return True
    return not name.upper().startswith(_SAFE_TEST_PREFIXES)


def _iter_assigned_names(tree: ast.AST) -> list[tuple[str, ast.expr | None, int]]:
    """Extrae tuplas (nombre, valor, línea) de asignaciones simples y anotadas.

    @param tree: Árbol AST del archivo.
    @returns: Lista de asignaciones a variables simples.
    """
    pairs: list[tuple[str, ast.expr | None, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    pairs.append((target.id, node.value, node.lineno))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            pairs.append((node.target.id, node.value, node.lineno))
    return pairs


@register_ast_rule
def rule_no_hardcoded_secret(tree: ast.AST, file_path: str) -> list[dict[str, Any]]:
    """Detecta credenciales o tokens hardcodeados en asignaciones literales.

    @param tree: Árbol AST del archivo.
    @param file_path: Ruta mostrada en el reporte.
    @returns: Lista de violaciones NO_HARDCODED_SECRET.
    """
    findings: list[dict[str, Any]] = []
    for name, value, lineno in _iter_assigned_names(tree):
        if _is_hardcoded_secret_assignment(name, value):
            findings.append(
                _violation(
                    file=file_path,
                    line=lineno,
                    rule="NO_HARDCODED_SECRET",
                    source="ast",
                    severity="CRITICAL",
                    message=f"Credencial o secreto hardcodeado en variable '{name}'.",
                    suggestion="Carga el secreto desde entorno o genéralo en runtime.",
                )
            )
    return findings


def scan_source(source: str, file_label: str = "<memory>") -> list[dict[str, Any]]:
    """Ejecuta todas las reglas registradas en AST_RULES sobre código en memoria.

    @param source: Código fuente Python.
    @param file_label: Nombre de archivo a reportar en cada hallazgo.
    @returns: Lista ordenada de violaciones AST.
    """
    try:
        tree = ast.parse(source, filename=file_label)
    except SyntaxError as exc:
        return [
            _violation(
                file=file_label,
                line=exc.lineno or 1,
                rule="SYNTAX_ERROR",
                source="ast",
                severity="CRITICAL",
                message=f"Error de sintaxis: {exc.msg}",
                suggestion="Corrige la sintaxis Python antes de ejecutar el gate.",
            )
        ]
    findings: list[dict[str, Any]] = []
    for rule_fn in AST_RULES:
        findings.extend(rule_fn(tree, file_label))
    return sorted(findings, key=lambda item: (item["file"], item["line"], item["rule"]))


def _collect_python_files(target_path: Path) -> list[Path]:
    """Recopila archivos .py bajo la ruta objetivo excluyendo directorios ignorados.

    @param target_path: Archivo o directorio objetivo.
    @returns: Lista ordenada de archivos Python.
    """
    resolved = target_path.resolve()
    if resolved.is_file():
        return [resolved] if resolved.suffix == ".py" else []
    files: list[Path] = []
    for path in sorted(resolved.rglob("*.py")):
        if not any(part in _IGNORED_DIRS for part in path.parts):
            files.append(path)
    return files


def _normalize_ruff_item(item: dict[str, Any]) -> dict[str, Any]:
    """Convierte un hallazgo JSON de ruff al esquema común de violaciones.

    @param item: Objeto individual emitido por ruff --output-format json.
    @returns: Diccionario normalizado de violación.
    """
    return _violation(
        file=_display_path(Path(item["filename"])),
        line=int(item["location"]["row"]),
        rule=str(item.get("code") or "RUFF"),
        source="ruff",
        severity="MEDIUM",
        message=str(item.get("message", "")),
        suggestion="Corrige el hallazgo reportado por ruff check.",
    )


def _run_ruff(target_path: Path) -> list[dict[str, Any]]:
    """Ejecuta ruff check en modo JSON sin usar shell=True y normaliza hallazgos.

    Códigos de salida de ruff: `0` limpio, `1` con hallazgos lint. Cualquier otro
    código con `stdout` vacío se trata como fallo de ejecución/configuración.

    @param target_path: Archivo o directorio a analizar.
    @returns: Lista de violaciones normalizadas provenientes de ruff.
    """
    cfg = str(REPO_ROOT / "pyproject.toml")
    cmd = [sys.executable, "-m", "ruff", "check", "--config", cfg, "--output-format", "json"]
    cmd.append(str(target_path.resolve()))
    proc = subprocess.run(cmd, shell=False, capture_output=True, text=True, check=False)  # noqa: S603
    stdout = (proc.stdout or "").strip()
    if not stdout:
        if proc.returncode in (0, 1):
            return []
        stderr_msg = (proc.stderr or "").strip() or "ruff finalizó sin stdout ni detalle en stderr"
        return [
            _violation(
                file=_display_path(target_path),
                line=1,
                rule="RUFF_EXECUTION_ERROR",
                source="ruff",
                severity="HIGH",
                message=(
                    f"Fallo de ejecución de ruff (exit {proc.returncode}): {stderr_msg}"
                ),
                suggestion=(
                    "Revisa la configuración de ruff/pyproject.toml "
                    "y que el binario esté instalado."
                ),
            )
        ]
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        return [
            _violation(
                file=_display_path(target_path),
                line=1,
                rule="RUFF_EXECUTION_ERROR",
                source="ruff",
                severity="HIGH",
                message=f"Salida JSON inválida de ruff: {exc}",
                suggestion=(
                    "Ejecuta 'ruff check --output-format json' "
                    "manualmente para diagnosticar."
                ),
            )
        ]
    return [_normalize_ruff_item(item) for item in payload]


def _run_smoke_unit_tests() -> tuple[str, int, list[dict[str, Any]]]:
    """Ejecuta pruebas unitarias rápidas capturando toda salida para mantener JSON puro.

    @returns: Tupla (estado, exit_code, violaciones si falló).
    """
    cmd = [sys.executable, "-m", "pytest", "tests/unit", "-q", "--no-header"]
    proc = subprocess.run(  # noqa: S603
        cmd, shell=False, cwd=REPO_ROOT, capture_output=True, text=True, check=False
    )
    if proc.returncode == 0:
        return "passed", 0, []
    tail = (proc.stdout or proc.stderr or "Fallo en pytest tests/unit").strip().splitlines()
    msg = tail[-1] if tail else "Fallo en pytest tests/unit"
    violation = _violation(
        file="tests/unit",
        line=1,
        rule="SMOKE_UNIT_FAILED",
        source="pytest",
        severity="HIGH",
        message=msg,
        suggestion="Ejecuta 'pytest tests/unit -v' para inspeccionar el fallo.",
    )
    return "failed", int(proc.returncode), [violation]


def _scan_files_ast(files: list[Path]) -> list[dict[str, Any]]:
    """Aplica todas las reglas AST a cada archivo Python recolectado.

    @param files: Lista de rutas de archivos Python.
    @returns: Lista agregada de violaciones AST.
    """
    findings: list[dict[str, Any]] = []
    for path in files:
        content = path.read_text(encoding="utf-8")
        findings.extend(scan_source(content, _display_path(path)))
    return findings


def _build_gate_report(
    resolved: Path,
    files_scanned: int,
    ast_findings: list[dict[str, Any]],
    ruff_findings: list[dict[str, Any]],
    smoke: tuple[str, int, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Ensambla el reporte JSON final del AI Harness Gate.

    @param resolved: Ruta objetivo resuelta.
    @param files_scanned: Cantidad de archivos Python auditados.
    @param ast_findings: Hallazgos AST.
    @param ruff_findings: Hallazgos ruff.
    @param smoke: Tupla (estado, exit_code, hallazgos) de pytest unit.
    @returns: Reporte estructurado.
    """
    smoke_status, smoke_code, smoke_findings = smoke
    violations = sorted(
        [*ast_findings, *ruff_findings, *smoke_findings],
        key=lambda item: (item["file"], item["line"], item["rule"]),
    )
    return {
        "status": "passed" if not violations else "failed",
        "target": _display_path(resolved),
        "summary": {
            "files_scanned": files_scanned,
            "total_violations": len(violations),
            "ast_violations": len(ast_findings),
            "ruff_violations": len(ruff_findings),
            "smoke_status": smoke_status,
            "smoke_exit_code": smoke_code,
        },
        "violations": violations,
    }


def run_gate(target_path: Path, run_smoke: bool = True) -> dict[str, Any]:
    """Ejecuta el AI Harness Gate (AST + ruff + smoke unit tests) sobre una ruta.

    @param target_path: Archivo o directorio a auditar.
    @param run_smoke: Si es True ejecuta pytest tests/unit como smoke check.
    @returns: Diccionario JSON con status, summary y violations normalizadas.
    @raises FileNotFoundError: Si target_path no existe.
    """
    resolved = target_path.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Ruta objetivo no encontrada: {target_path}")
    files = _collect_python_files(resolved)
    smoke = _run_smoke_unit_tests() if run_smoke else ("skipped", 0, [])
    return _build_gate_report(
        resolved, len(files), _scan_files_ast(files), _run_ruff(resolved), smoke
    )


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI; emite exclusivamente JSON válido por stdout.

    @param argv: Argumentos opcionales (por defecto sys.argv[1:]).
    @returns: 0 si status == 'passed'; 1 ante cualquier violación o error.
    """
    args = sys.argv[1:] if argv is None else argv
    target = Path(args[0]) if args else REPO_ROOT
    try:
        result = run_gate(target, run_smoke=True)
    except Exception as exc:
        result = {
            "status": "failed",
            "target": str(target),
            "summary": {"total_violations": 1, "smoke_status": "skipped", "smoke_exit_code": 1},
            "violations": [
                _violation(
                    file=str(target),
                    line=1,
                    rule="GATE_ERROR",
                    source="ast",
                    severity="CRITICAL",
                    message=f"{type(exc).__name__}: {exc}",
                    suggestion="Verifica que la ruta objetivo exista y sea accesible.",
                )
            ],
        }
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
