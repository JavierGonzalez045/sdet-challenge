"""Pruebas de contrato y seguridad del servidor MCP de QA (Reto 6)."""

from __future__ import annotations
import ast
import json
import sqlite3
import tempfile
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final
import pytest
from mcp.client.session import ClientSession
from mcp.shared.memory import create_connected_server_and_client_session as connect
from app.auth import hash_password
from app.config import get_settings
from app.database import connect as db_connect
from app.database import create_schema
from app.money import decimal_to_cents, to_decimal
from mcp_server import qa_mcp_server
from mcp_server.qa_mcp_server import WORKSPACE_ROOT, mcp
from tests.config import get_test_settings

pytestmark = pytest.mark.mcp

EXPECTED_TOOLS: Final[frozenset[str]] = frozenset(
    {"run_ai_harness_gate", "inspect_account_readonly", "get_latest_qa_report"}
)
EXPECTED_RESOURCES: Final[frozenset[str]] = frozenset({"qa://rules/agents", "qa://config/slos"})


@asynccontextmanager
async def open_mcp_session() -> AsyncIterator[ClientSession]:
    """Abre una sesión MCP in-memory conectada al servidor FastMCP."""
    async with connect(mcp) as session:
        yield session


def _parse_tool_payload(result: Any) -> dict[str, Any]:
    """Extrae el diccionario JSON devuelto por una Tool MCP."""
    assert result.isError is False, f"Tool devolvió error: {result}"
    assert result.content, "Tool sin contenido"
    payload = json.loads(result.content[0].text)
    assert isinstance(payload, dict)
    return payload


async def _call_report(session: ClientSession, suite: str) -> dict[str, Any]:
    """Invoca get_latest_qa_report y retorna su payload JSON."""
    return _parse_tool_payload(await session.call_tool("get_latest_qa_report", {"suite": suite}))


def _seed_temp_account(db_path: Path) -> None:
    """Inicializa una SQLite temporal con un usuario y una cuenta DOP."""
    account_id = f"DO-MCP-{uuid.uuid4().hex[:8]}"
    username = f"mcp_user_{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC).isoformat()
    with closing(db_connect(db_path=db_path)) as conn:
        create_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO users (id, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (username, username, hash_password("TestPass-123!"), now),
        )
        conn.execute(
            "INSERT INTO accounts "
            "(account_id, owner_username, currency, balance_cents, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (account_id, username, "DOP", decimal_to_cents(to_decimal("1500.00")), now),
        )
        conn.commit()


def _read_first_account(db_path: Path) -> tuple[str, int]:
    """Lee account_id y balance_cents de la primera cuenta."""
    with closing(sqlite3.connect(db_path)) as conn:
        row = conn.execute("SELECT account_id, balance_cents FROM accounts LIMIT 1").fetchone()
    assert row is not None
    return row[0], row[1]


def _write_minimal_qa_reports(reports_dir: Path) -> None:
    """Genera reportes mínimos válidos de playwright, locust y evals."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "playwright-junit.xml").write_text(
        '<?xml version="1.0"?><testsuites>'
        '<testsuite name="pytest" tests="2" failures="0" errors="0" skipped="0"/>'
        "</testsuites>",
        encoding="utf-8",
    )
    locust_payload = {
        "ok": True,
        "p95_ms": 42,
        "error_rate_pct": "0.0",
        "integrity_ok": True,
        "violations": [],
    }
    (reports_dir / "locust-summary.json").write_text(json.dumps(locust_payload), encoding="utf-8")
    (reports_dir / "evals-report.json").write_text(
        json.dumps({"status": "passed", "summary": {"total_cases": 12, "accuracy": 1.0}}),
        encoding="utf-8",
    )


def _clear_settings_caches() -> None:
    """Invalida cachés de configuración compartidas entre SUT y MCP."""
    get_settings.cache_clear()
    get_test_settings.cache_clear()
    qa_mcp_server.get_settings.cache_clear()


@pytest.fixture()
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Crea una SQLite aislada y apunta DATABASE_PATH hacia ella."""
    db_path = tmp_path / "mcp_readonly.db"
    _seed_temp_account(db_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    _clear_settings_caches()
    yield db_path
    _clear_settings_caches()


async def test_list_tools_and_resources_contracts() -> None:
    """Valida descubrimiento del protocolo y esquemas tipados de entrada."""
    async with open_mcp_session() as session:
        tools = await session.list_tools()
        by_name = {tool.name: tool for tool in tools.tools}
        assert EXPECTED_TOOLS.issubset(by_name)

        gate_schema = by_name["run_ai_harness_gate"].inputSchema
        assert gate_schema["type"] == "object"
        assert gate_schema["properties"]["target_path"]["type"] == "string"
        assert "account_id" in by_name["inspect_account_readonly"].inputSchema["properties"]

        suite_enum = set(by_name["get_latest_qa_report"].inputSchema["properties"]["suite"]["enum"])
        assert {"playwright", "locust", "evals"}.issubset(suite_enum)

        resources = await session.list_resources()
        assert EXPECTED_RESOURCES.issubset({str(resource.uri) for resource in resources.resources})


async def test_run_ai_harness_gate_happy_path() -> None:
    """Ejecuta run_ai_harness_gate sobre tests/unit sin violaciones."""
    async with open_mcp_session() as session:
        result = await session.call_tool("run_ai_harness_gate", {"target_path": "tests/unit"})
    payload = _parse_tool_payload(result)
    assert payload["ok"] is True
    assert payload["status"] == "passed"
    assert payload["summary"]["total_violations"] == 0


async def test_inspect_account_readonly_happy_path(temp_db: Path) -> None:
    """Consulta una cuenta válida en modo solo lectura sin mutar SQLite."""
    account_id, balance_before = _read_first_account(temp_db)
    async with open_mcp_session() as session:
        result = await session.call_tool("inspect_account_readonly", {"account_id": account_id})
    payload = _parse_tool_payload(result)

    assert payload["ok"] is True
    assert payload["account_id"] == account_id
    assert payload["balance_cents"] == balance_before
    assert isinstance(payload["recent_transfers"], list)
    assert _read_first_account(temp_db)[1] == balance_before


async def test_get_latest_qa_report_existing_and_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resume los 3 formatos de reporte y maneja el caso missing."""
    fake_root = tmp_path / "workspace"
    reports_dir = fake_root / "reports"
    _write_minimal_qa_reports(reports_dir)
    monkeypatch.setattr(qa_mcp_server, "WORKSPACE_ROOT", fake_root)

    async with open_mcp_session() as session:
        playwright = await _call_report(session, "playwright")
        locust = await _call_report(session, "locust")
        evals = await _call_report(session, "evals")
        assert playwright["ok"] and playwright["summary"]["tests"] == 2
        assert locust["ok"] and locust["summary"]["p95_ms"] == 42
        assert evals["ok"] and evals["status"] == "passed"

        (reports_dir / "playwright-junit.xml").unlink()
        missing = await _call_report(session, "playwright")
        assert missing["status"] == "missing"
        assert "playwright-junit.xml" in missing["path"]


async def test_resources_agents_and_slos() -> None:
    """Lee los Resources qa://rules/agents y qa://config/slos."""
    async with open_mcp_session() as session:
        agents = await session.read_resource("qa://rules/agents")
        slos = await session.read_resource("qa://config/slos")

    agents_text = agents.contents[0].text
    assert "Decimal" in agents_text and "wait_for_timeout" in agents_text

    slos_payload = json.loads(slos.contents[0].text)
    settings = get_test_settings()
    assert slos_payload["slo_p95_latency_ms"] == settings.slo_p95_latency_ms
    assert slos_payload["slo_max_error_rate_pct"] == settings.slo_max_error_rate_pct
    assert slos_payload["slo_min_ai_accuracy"] == settings.slo_min_ai_accuracy


async def test_rejects_path_traversal() -> None:
    """Rechaza path traversal y rutas absolutas fuera del workspace."""
    attacks = [
        "../../etc/passwd",
        "/etc/passwd",
        str(Path(tempfile.gettempdir()) / "outside-sdet-challenge.py"),
    ]
    async with open_mcp_session() as session:
        for target in attacks:
            result = await session.call_tool("run_ai_harness_gate", {"target_path": target})
            payload = _parse_tool_payload(result)
            assert payload["ok"] is False
            assert "fuera del workspace" in payload["error"].lower()


async def test_rejects_sql_injection_account_id() -> None:
    """Rechaza inyección SQL en account_id antes de abrir SQLite."""
    async with open_mcp_session() as session:
        result = await session.call_tool(
            "inspect_account_readonly",
            {"account_id": "DO-1001' OR '1'='1"},
        )
    payload = _parse_tool_payload(result)
    assert payload["ok"] is False
    assert "inválido" in payload["error"].lower()


def test_server_source_never_uses_shell_true() -> None:
    """Comprueba vía AST que el servidor MCP nunca usa shell=True."""
    source_path = WORKSPACE_ROOT / "mcp_server" / "qa_mcp_server.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(source_path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for kw in node.keywords:
            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                pytest.fail(f"shell=True prohibido en {source_path.name}:{node.lineno}")
    assert "shell=True" not in source
