"""Salida de consola tipo k6 para corridas headless de Locust."""

from __future__ import annotations
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
import gevent
import locust.stats as locust_stats
from locust.env import Environment
from locust.stats import RequestStats, StatsEntry
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from performance.profiles.workloads import WorkloadProfile, get_active_profile
from tests.config import TestSettings, get_test_settings

_LIVE_INTERVAL_SEC = 0.5
_PERCENTILES = (0.50, 0.95, 0.99)
_REPORT_WIDTH = 100
_NAME_WIDTH = 38
_VERDICT_PATH = Path(__file__).resolve().parents[2] / "reports" / "locust-verdict.md"
_HTML_REPORT = "reports/locust-report.html"


def open_html_command() -> str:
    """Comando nativo para abrir el HTML: open (macOS), xdg-open (Linux), start (Windows)."""
    if sys.platform == "darwin":
        return f"open {_HTML_REPORT}"
    if sys.platform == "win32":
        return f"start {_HTML_REPORT}"
    return f"xdg-open {_HTML_REPORT}"


def _console_environ() -> dict[str, str]:
    """Fija COLUMNS para que Rich respete el ancho uniforme del reporte."""
    env = dict(os.environ)
    env["COLUMNS"] = str(_REPORT_WIDTH)
    return env


_console = Console(
    stderr=False,
    highlight=False,
    markup=False,
    width=_REPORT_WIDTH,
    height=40,
    soft_wrap=False,
    _environ=_console_environ(),
)
_live_greenlet: gevent.Greenlet | None = None
_live_display: Live | None = None
_run_started_at: float | None = None
_run_seconds: float = 60.0
_target_users: int = 0


def _silence_locust_ascii() -> None:
    """Desactiva las tablas ASCII por defecto de Locust."""
    locust_stats.print_stats = lambda *_args, **_kwargs: None  # type: ignore[assignment]
    locust_stats.print_percentile_stats = lambda *_args, **_kwargs: None  # type: ignore[assignment]
    locust_stats.print_error_report = lambda *_args, **_kwargs: None  # type: ignore[assignment]


_silence_locust_ascii()


def _ms(value: float | int | None) -> str:
    """Formatea milisegundos para la tabla."""
    if value is None:
        return "-"
    return f"{int(value)}"


def _pct(ratio: float) -> str:
    """Formatea un ratio 0..1 como porcentaje."""
    return f"{ratio * 100:.2f}%"


def _parse_duration_seconds(raw: str) -> float:
    """Convierte duraciones Locust (`60s`, `2m`, `1h30m`) a segundos."""
    text = raw.strip().lower()
    if text.isdigit():
        return float(text)
    total = 0.0
    for number, unit in re.findall(r"(\d+(?:\.\d+)?)([smh])", text):
        value = float(number)
        if unit == "h":
            total += value * 3600
        elif unit == "m":
            total += value * 60
        else:
            total += value
    return total if total > 0 else 60.0


def _entry_name(entry: StatsEntry, *, total: StatsEntry) -> str:
    """Nombre legible del endpoint; Aggregated para el total."""
    if entry is total:
        return "Aggregated"
    return entry.name


def _sorted_entries(stats: RequestStats) -> list[StatsEntry]:
    """Entradas ordenadas por nombre, sin el total."""
    return [stats.entries[key] for key in sorted(stats.entries.keys())]


def _fixed_table(title: str) -> Table:
    """Tabla Rich con ancho fijo uniforme para todos los reportes."""
    return Table(
        title=title,
        width=_REPORT_WIDTH,
        expand=True,
        show_lines=False,
        pad_edge=False,
        header_style="bold cyan",
        title_style="bold",
        border_style="bright_black",
    )


def _kv_table(title: str, rows: list[tuple[str, str | Text]], *, border: str) -> Table:
    """Tabla clave/valor del mismo ancho que Summary y percentiles."""
    table = _fixed_table(title)
    table.add_column("Campo", style="dim", width=18, min_width=18, max_width=18, no_wrap=True)
    table.add_column("Valor", ratio=1, overflow="fold")
    for key, value in rows:
        table.add_row(key, value)
    table.border_style = border
    return table


def _name_column(table: Table) -> None:
    """Columna Name idéntica en Summary y percentiles."""
    table.add_column(
        "Name",
        width=_NAME_WIDTH,
        min_width=_NAME_WIDTH,
        max_width=_NAME_WIDTH,
        no_wrap=True,
        overflow="ellipsis",
    )


def _stats_table(stats: RequestStats, *, current: bool, title: str) -> Table:
    """Construye la tabla de endpoints con latencias y RPS."""
    table = _fixed_table(title)
    _name_column(table)
    table.add_column("#", justify="right", width=6, no_wrap=True)
    table.add_column("Fails", justify="right", width=12, no_wrap=True)
    table.add_column("Avg", justify="right", width=6, no_wrap=True)
    table.add_column("Max", justify="right", width=6, no_wrap=True)
    table.add_column("p95", justify="right", width=6, no_wrap=True)
    table.add_column("req/s", justify="right", width=7, no_wrap=True)

    for entry in [*_sorted_entries(stats), stats.total]:
        rps = entry.current_rps if current else entry.total_rps
        p95 = entry.get_response_time_percentile(0.95) if entry.num_requests else None
        table.add_row(
            _entry_name(entry, total=stats.total),
            str(entry.num_requests),
            f"{entry.num_failures} ({_pct(entry.fail_ratio)})",
            _ms(entry.avg_response_time),
            _ms(entry.max_response_time),
            _ms(p95),
            f"{rps or 0:.2f}",
            style="bold" if entry is stats.total else None,
        )
    return table


def _percentile_table(stats: RequestStats) -> Table:
    """Construye la tabla de percentiles clave por endpoint."""
    table = _fixed_table("Response time percentiles (ms)")
    _name_column(table)
    table.add_column("p50", justify="right", ratio=1, no_wrap=True)
    table.add_column("p95", justify="right", ratio=1, no_wrap=True)
    table.add_column("p99", justify="right", ratio=1, no_wrap=True)
    table.add_column("#", justify="right", ratio=1, no_wrap=True)

    for entry in [*_sorted_entries(stats), stats.total]:
        values = [
            _ms(entry.get_response_time_percentile(p) if entry.num_requests else None)
            for p in _PERCENTILES
        ]
        table.add_row(
            _entry_name(entry, total=stats.total),
            *values,
            str(entry.num_requests),
            style="bold" if entry is stats.total else None,
        )
    return table


def _format_clock(seconds: float) -> str:
    """Formatea segundos como mm:ss estilo k6."""
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def _progress_fraction() -> float:
    """Avance 0..1 según el run-time configurado."""
    if _run_started_at is None or _run_seconds <= 0:
        return 0.0
    return min(1.0, max(0.0, (time.monotonic() - _run_started_at) / _run_seconds))


def _progress_bar(fraction: float, width: int = 40) -> str:
    """Barra ASCII estilo k6: [====>----]."""
    space = max(8, width)
    filled = int(space * min(1.0, max(0.0, fraction)))
    if filled >= space:
        return "[" + ("=" * space) + "]"
    if filled <= 0:
        return "[" + (">" + "-" * (space - 1)) + "]"
    return "[" + ("=" * (filled - 1) + ">" + "-" * (space - filled)) + "]"


def _live_view(environment: Environment) -> Group:
    """Vista en vivo: barra de progreso + métricas, redibujada in-place."""
    stats = environment.stats
    runner = environment.runner
    users = runner.user_count if runner is not None else 0
    total = stats.total
    p95 = total.get_response_time_percentile(0.95) if total.num_requests else None
    elapsed = 0.0 if _run_started_at is None else time.monotonic() - _run_started_at
    fraction = _progress_fraction()
    target = _target_users or users

    bar_line = Text.assemble(
        ("banking  ", "cyan"),
        (_progress_bar(fraction), "cyan"),
        (f"  {users}/{target} users  ", "white"),
        (f"{_format_clock(elapsed)}/{_format_clock(_run_seconds)}", "dim"),
    )
    headline = Text.assemble(
        ("running", "bold cyan"),
        (f"  users={users}", "white"),
        (f"  reqs={total.num_requests}", "white"),
        (f"  fails={total.num_failures}({_pct(total.fail_ratio)})", "white"),
        (f"  rps={total.current_rps or 0:.2f}", "white"),
        (f"  p95={_ms(p95)}ms", "bold yellow"),
    )
    return Group(bar_line, headline)


def _shape_source(env_key: str, profile_value: int | str | None) -> str:
    """Indica de dónde salió users/spawn/run_time: env, profile o settings."""
    if env_key in os.environ:
        return "env"
    if profile_value is not None:
        return "profile"
    return "settings"


def print_opening_banner(
    settings: TestSettings | None = None,
    profile: WorkloadProfile | None = None,
    host: str | None = None,
) -> None:
    """Imprime el banner inicial con los parámetros de la corrida (estilo k6)."""
    cfg = settings or get_test_settings()
    active = profile or get_active_profile()
    users_src = _shape_source("LOCUST_USERS", active.users)
    spawn_src = _shape_source("LOCUST_SPAWN_RATE", active.spawn_rate)
    run_src = _shape_source("LOCUST_RUN_TIME", active.run_time)
    rows = [
        ("execution", "local / headless"),
        ("host", host or cfg.target_host),
        ("users", f"{cfg.locust_users}  [{users_src}]"),
        ("spawn_rate", f"{cfg.locust_spawn_rate}/s  [{spawn_src}]"),
        ("run_time", f"{cfg.locust_run_time}  [{run_src}]"),
        ("traffic_mix", f"{active.name} · {active.mix_label()}"),
        ("slo_p95", f"< {cfg.slo_p95_latency_ms} ms"),
        ("slo_errors", f"< {cfg.slo_max_error_rate_pct} % (5xx/timeouts)"),
    ]
    body = Table.grid(padding=(0, 2), expand=True)
    body.add_column(style="dim", width=14, no_wrap=True)
    body.add_column()
    for key, value in rows:
        body.add_row(key, value)
    _console.print()
    _console.print(
        Panel(
            body,
            title="Locust load test",
            subtitle="performance/",
            border_style="cyan",
            width=_REPORT_WIDTH,
            padding=(0, 1),
        )
    )
    _console.print()


def start_live_reporter(environment: Environment) -> None:
    """Arranca el refresco in-place de progreso (barra + métricas)."""
    global _live_greenlet, _live_display, _run_started_at, _run_seconds, _target_users
    stop_live_reporter()

    settings = get_test_settings()
    _run_started_at = time.monotonic()
    _run_seconds = _parse_duration_seconds(settings.locust_run_time)
    runner = environment.runner
    _target_users = int(runner.target_user_count) if runner is not None else settings.locust_users

    use_live = _console.is_terminal

    def _loop() -> None:
        global _live_display
        if use_live:
            _live_display = Live(
                _live_view(environment),
                console=_console,
                refresh_per_second=4,
                transient=True,
            )
            _live_display.start()
            try:
                while True:
                    _live_display.update(_live_view(environment))
                    gevent.sleep(_LIVE_INTERVAL_SEC)
            except (KeyboardInterrupt, gevent.GreenletExit):
                return
            finally:
                display = _live_display
                _live_display = None
                if display is not None and display.is_started:
                    display.stop()
            return

        try:
            while True:
                _console.print(_live_view(environment))
                gevent.sleep(2.0)
        except (KeyboardInterrupt, gevent.GreenletExit):
            return

    _live_greenlet = gevent.spawn(_loop)


def stop_live_reporter() -> None:
    """Detiene el refresco en vivo si está activo."""
    global _live_greenlet, _live_display
    display = _live_display
    _live_display = None
    if display is not None and display.is_started:
        display.stop()
    greenlet = _live_greenlet
    _live_greenlet = None
    if greenlet is None:
        return
    greenlet.kill(block=False)


def print_cancelled() -> None:
    """Mensaje limpio cuando la corrida se cancela con Ctrl+C."""
    stop_live_reporter()
    _console.print()
    _console.print(Text("Corrida cancelada (Ctrl+C). Locust detenido.", style="bold yellow"))


def _slo_rows(summary: dict[str, Any]) -> list[tuple[str, str | Text]]:
    """Filas del bloque SLO gate."""
    ok = bool(summary.get("ok"))
    status = Text("PASS", style="bold green") if ok else Text("FAIL", style="bold red")
    rows: list[tuple[str, str | Text]] = [
        ("status", status),
        ("p95", f"{summary.get('p95_ms')} ms  (SLO < {summary.get('p95_threshold_ms')} ms)"),
        (
            "error rate",
            (
                f"{summary.get('error_rate_pct')} %  "
                f"(SLO < {summary.get('error_rate_threshold_pct')} %)"
            ),
        ),
        ("requests", str(summary.get("requests"))),
        ("5xx/timeouts", str(summary.get("unexpected_failures"))),
        ("client 4xx", str(summary.get("client_errors"))),
        ("integrity", "ok" if summary.get("integrity_ok") else "FAILED"),
    ]
    violations = summary.get("violations") or []
    if violations:
        rows.append(("violations", "\n".join(str(item) for item in violations)))
    return rows


def _check_line(ok: bool, label: str, detail: str) -> str:
    """Línea de checklist del veredicto."""
    mark = "PASS" if ok else "FAIL"
    return f"- [{mark}] {label}: {detail}"


def _verdict_markdown(
    summary: dict[str, Any],
    settings: TestSettings,
    profile: WorkloadProfile,
) -> str:
    """Texto entendible de cierre del Reto 3."""
    ok = bool(summary.get("ok"))
    headline = "CUMPLE — SLOs e integridad OK" if ok else "NO CUMPLE — SLO o integridad fallaron"
    p95_limit = int(summary.get("p95_threshold_ms") or settings.slo_p95_latency_ms)
    p95_ok = summary.get("p95_ms") is not None and int(summary["p95_ms"]) < p95_limit
    rate_raw = summary.get("error_rate_pct")
    try:
        rate_ok = rate_raw is not None and float(rate_raw) < float(
            summary.get("error_rate_threshold_pct") or settings.slo_max_error_rate_pct
        )
    except (TypeError, ValueError):
        rate_ok = False
    integrity_ok = bool(summary.get("integrity_ok"))
    lines = [
        f"# {headline}",
        "",
        "Veredicto legible de la corrida Locust "
        f"(traffic_mix `{profile.name}` {profile.short_mix()}, SLOs e integridad financiera).",
        "",
        "## Parámetros",
        f"- host: `{settings.target_host}`",
        f"- users: `{settings.locust_users}`",
        f"- spawn_rate: `{settings.locust_spawn_rate}/s`",
        f"- run_time: `{settings.locust_run_time}`",
        f"- traffic_mix: `{profile.name}` ({profile.mix_label()})",
        "",
        "## Checklist",
        _check_line(True, "Mezcla de tráfico", profile.mix_label()),
        _check_line(
            p95_ok,
            "SLO latencia p95",
            f"{summary.get('p95_ms')} ms < {summary.get('p95_threshold_ms')} ms",
        ),
        _check_line(
            rate_ok,
            "SLO errores de servidor",
            f"{summary.get('error_rate_pct')} % < {summary.get('error_rate_threshold_pct')} %",
        ),
        _check_line(
            integrity_ok,
            "Integridad financiera",
            "sin saldos negativos ni débitos duplicados por Idempotency-Key",
        ),
        _check_line(ok, "Exit code / pipeline", "0 solo si todos los checks pasan"),
        "",
        "## Artefactos",
        "- `reports/locust-report.html`",
        "- `reports/locust_stats.csv`",
        "- `reports/locust-summary.json`",
        "- `reports/locust-integrity.json`",
        "- `reports/locust-verdict.md` (este archivo)",
        "",
        "## Abrir el HTML",
        "```bash",
        open_html_command(),
        "```",
        "",
    ]
    if summary.get("violations"):
        lines.extend(["## Violaciones", *[f"- {item}" for item in summary["violations"]], ""])
    return "\n".join(lines)


def _write_verdict(
    summary: dict[str, Any],
    settings: TestSettings,
    profile: WorkloadProfile,
) -> Path:
    """Persiste el veredicto legible de la corrida Locust."""
    _VERDICT_PATH.parent.mkdir(parents=True, exist_ok=True)
    _VERDICT_PATH.write_text(_verdict_markdown(summary, settings, profile), encoding="utf-8")
    return _VERDICT_PATH


def _verdict_table(summary: dict[str, Any], profile: WorkloadProfile) -> Table:
    """Bloque final de veredicto con el mismo ancho fijo."""
    ok = bool(summary.get("ok"))
    status = Text("CUMPLE — SLOs e integridad OK", style="bold green") if ok else Text(
        "NO CUMPLE — SLO o integridad fallaron",
        style="bold red",
    )
    return _kv_table(
        "Veredicto",
        [
            ("resultado", status),
            ("traffic_mix", f"{profile.name} · {profile.short_mix()}"),
            ("p95", f"{summary.get('p95_ms')} ms"),
            ("error rate", f"{summary.get('error_rate_pct')} %"),
            ("integrity", "ok" if summary.get("integrity_ok") else "FAILED"),
            ("veredicto", "reports/locust-verdict.md"),
            ("abrir HTML", open_html_command()),
        ],
        border="green" if ok else "red",
    )


def print_final_report(environment: Environment, summary: dict[str, Any]) -> None:
    """Imprime resumen uniforme, veredicto y comando del HTML."""
    stop_live_reporter()
    settings = get_test_settings()
    profile = get_active_profile()
    _write_verdict(summary, settings, profile)
    stats = environment.stats
    ok = bool(summary.get("ok"))
    open_cmd = open_html_command()

    _console.print()
    _console.print(_stats_table(stats, current=False, title="Summary"))
    _console.print(_percentile_table(stats))
    _console.print(_kv_table("SLO gate", _slo_rows(summary), border="green" if ok else "red"))
    _console.print(_verdict_table(summary, profile))
    _console.print(
        Text(
            "Artefactos: reports/locust-report.html · locust_stats.csv · "
            "locust-summary.json · locust-integrity.json · locust-verdict.md",
            style="dim",
        )
    )
    _console.print(Text(f"Ver HTML: {open_cmd}", style="bold cyan"))
