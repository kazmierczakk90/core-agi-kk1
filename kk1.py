#!/usr/bin/env python3
"""
KK1 Core v2.0 — CLI Entry Point.

Modułowy system poznawczo-strategiczny dla agentów AI.
Interfejs wiersza poleceń obsługujący pełen pipeline FUKO-FLOW,
zarządzanie agentami, pamięcią, dashboardem oraz auto-ulepszaniem.

Użycie:
    python kk1.py --help
    python kk1.py process "Przykładowe zadanie"
    python kk1.py dashboard
    python kk1.py agents list
    python kk1.py memory search "strategia"
    python kk1.py improve cycle
    python kk1.py system stats
    python kk1.py config show
    python kk1.py protocol init-layer W4
    python kk1.py protocol state-dump

Autor: KK1 Core v2.0
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import textwrap
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Union

# --- Importy modułów wewnętrznych (opcjonalne — ładowane leniwie w handlerach) ---
try:
    from modules.protocol_engine import ProtocolEngine  # type: ignore[import-untyped]
except ImportError:
    ProtocolEngine = None  # type: ignore[misc,assignment]

try:
    from modules.checkpoint_manager import CheckpointManager  # type: ignore[import-untyped]
except ImportError:
    CheckpointManager = None  # type: ignore[misc,assignment]

# W0 / W1 — graceful fallback
try:
    from modules.w0_ingestion import DataIngestionEngine, IngestedData, SourceType  # type: ignore[import-untyped]
except ImportError:
    DataIngestionEngine = None  # type: ignore[misc,assignment]
    IngestedData = None  # type: ignore[misc,assignment]
    SourceType = None  # type: ignore[misc,assignment]

try:
    from modules.w1_identity_core import IdentityCoreEngine, IdentityResult  # type: ignore[import-untyped]
except ImportError:
    IdentityCoreEngine = None  # type: ignore[misc,assignment]
    IdentityResult = None  # type: ignore[misc,assignment]

# --- Konfiguracja logowania ---
logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("kk1")

# --- Stałe systemowe ---
VERSION: str = "2.0.0"
DEFAULT_DB_DIR: str = os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
CONFIG_FILENAME: str = "kk1_config.yaml"


# --- Formatowanie wyjścia ---


def _simple_yaml_dumps(data: Any, indent: int = 0) -> str:
    """Prosty dumper YAML dla podstawowych typów (dict, list, str, int, float, bool, None).

    Używany jako fallback gdy biblioteka PyYAML nie jest dostępna.

    Args:
        data: Dane do zserializowania.
        indent: Aktualny poziom wcięcia (wielokrotność 2 spacji).

    Returns:
        Ciąg znaków w formacie YAML-like.
    """
    prefix = "  " * indent
    if isinstance(data, dict):
        if not data:
            return "{}"
        lines: List[str] = []
        for key, value in data.items():
            if isinstance(value, (dict, list)) and value:
                lines.append(f"{prefix}{key}:")
                lines.append(_simple_yaml_dumps(value, indent + 1))
            else:
                lines.append(f"{prefix}{key}: {_simple_yaml_scalar(value)}")
        return "\n".join(lines)
    elif isinstance(data, list):
        if not data:
            return prefix + "[]"
        lines = []
        for item in data:
            if isinstance(item, dict):
                # Pierwszy klucz dict z '-' jako element listy
                first = True
                for k, v in item.items():
                    if first:
                        lines.append(f"{prefix}- {k}: {_simple_yaml_scalar(v)}")
                        first = False
                    else:
                        lines.append(f"{prefix}  {k}: {_simple_yaml_scalar(v)}")
            else:
                lines.append(f"{prefix}- {_simple_yaml_scalar(item)}")
        return "\n".join(lines)
    else:
        return f"{prefix}{_simple_yaml_scalar(data)}"


def _simple_yaml_scalar(value: Any) -> str:
    """Konwertuje skalarną wartość do bezpiecznego ciągu YAML.

    Args:
        value: Wartość skalarna.

    Returns:
        Reprezentacja tekstowa w YAML.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    # Str: zabezpieczenie znaków specjalnych
    s = str(value)
    if any(ch in s for ch in [":", "#", "{", "}", "[", "]", ",", "&", "*", "!", "|", ">", "'", '"', "%", "@", "`"]):
        escaped = s.replace('"', '\\"')
        return f'"{escaped}"'
    return s


def _try_yaml() -> Optional[Any]:
    """Próbuje zaimportować bibliotekę yaml (PyYAML).

    Returns:
        Moduł yaml jeśli dostępny, w przeciwnym razie None.
    """
    try:
        import yaml  # type: ignore[import-untyped]

        return yaml
    except ImportError:
        return None


def format_output(
    data: Union[Dict[str, Any], List[Any]],
    fmt: str = "json",
    table_formatter: Optional[Any] = None,
) -> str:
    """Formatuje dane wyjściowe do wybranego formatu (json, yaml, table).

    Args:
        data: Dane do sformatowania.
        fmt: Format wyjściowy — 'json', 'yaml' lub 'table'.
        table_formatter: Opcjonalna funkcja formatująca do trybu 'table'.

    Returns:
        Sformatowany ciąg znaków gotowy do wypisania.

    Raises:
        ValueError: Gdy format jest nieobsługiwany i brak formattera tabeli.
    """
    if fmt == "json":
        return json.dumps(data, indent=2, ensure_ascii=False, default=str)

    if fmt == "yaml":
        yaml_mod = _try_yaml()
        if yaml_mod is not None:
            return yaml_mod.dump(data, default_flow_style=False, allow_unicode=True, sort_keys=False)
        return _simple_yaml_dumps(data)

    if fmt == "table":
        if table_formatter is not None:
            return table_formatter(data)
        # Domyślny fallback tabeli: sformatowany JSON z nagłówkiem
        return "[TABLE MODE — brak dedykowanego formattera]\n" + json.dumps(
            data, indent=2, ensure_ascii=False, default=str
        )

    # Nieznany format — zwracamy JSON jako fallback
    logger.warning("Nieznany format '%s', fallback do JSON.", fmt)
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


def _indent_block(text: str, width: int = 4) -> str:
    """Wcięcie całego bloku tekstu o daną liczbę spacji.

    Args:
        text: Tekst do wcięcia.
        width: Liczba spacji wcięcia.

    Returns:
        Wcięty tekst.
    """
    indent = " " * width
    return "\n".join(indent + line if line else line for line in text.splitlines())


# --- Formattery tabeli (human-readable) ---


def _table_dashboard(data: Dict[str, Any]) -> str:
    """Formatuje dashboard do postaci czytelnej tabeli tekstowej.

    Args:
        data: Słownik z danymi dashboardu (5 paneli).

    Returns:
        Sformatowany ciąg znaków.
    """
    lines: List[str] = []
    lines.append("=" * 60)
    lines.append("KK1 CORE v2.0 — DASHBOARD")
    lines.append("=" * 60)
    lines.append(f"  Wygenerowano: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    for panel_name, panel_data in data.items():
        lines.append(f"--- Panel: {panel_name} ---")
        if isinstance(panel_data, dict):
            for key, value in panel_data.items():
                val_str = str(value) if not isinstance(value, dict) else json.dumps(value, indent=2, ensure_ascii=False)
                # Zawijanie długich wartości
                wrapped = textwrap.fill(val_str, width=55, initial_indent=" " * 22, subsequent_indent=" " * 22)
                key_part = f"  {key:18}"
                if "\n" in wrapped:
                    lines.append(key_part)
                    lines.append(wrapped)
                else:
                    lines.append(f"{key_part}{val_str}")
        elif isinstance(panel_data, list):
            for idx, item in enumerate(panel_data[:10], 1):
                lines.append(f"  [{idx}] {item}")
            if len(panel_data) > 10:
                lines.append(f"  ... (+{len(panel_data) - 10} więcej)")
        else:
            lines.append(f"  {panel_data}")
        lines.append("")

    lines.append("=" * 60)
    return "\n".join(lines)


def _table_agents_list(data: Any) -> str:
    """Formatuje listę agentów do postaci tabeli.

    Args:
        data: Lista słowników agentów lub słownik z kluczem 'agents'.

    Returns:
        Sformatowany ciąg znaków.
    """
    agents: List[Dict[str, Any]] = []
    if isinstance(data, list):
        agents = data
    elif isinstance(data, dict):
        agents = data.get("agents", [])
    else:
        return f"Nieoczekiwany format danych: {type(data)}"

    if not agents:
        return "Brak agentów w systemie."

    lines: List[str] = []
    lines.append("=" * 75)
    lines.append(f"{'ID':<18} {'NAZWA':<22} {'WARSTWA':<10} {'STAN':<10} {'ZADANIA':>8}")
    lines.append("-" * 75)
    for ag in agents:
        agent_id = str(ag.get("id", "?"))[:16]
        name = str(ag.get("name", "?"))[:20]
        layer = str(ag.get("layer", "?"))[:8]
        state = str(ag.get("state", "?"))[:8]
        tasks = ag.get("tasks_completed", "?")
        lines.append(f"{agent_id:<18} {name:<22} {layer:<10} {state:<10} {tasks:>8}")
    lines.append("=" * 75)
    lines.append(f"  Razem: {len(agents)} agentów")
    return "\n".join(lines)


def _table_agent_health(data: Any) -> str:
    """Formatuje health check agentów do postaci tabeli.

    Args:
        data: Lista niezdrowych agentów lub słownik.

    Returns:
        Sformatowany ciąg znaków.
    """
    unhealthy: List[Dict[str, Any]] = []
    if isinstance(data, list):
        unhealthy = data
    elif isinstance(data, dict):
        unhealthy = data.get("unhealthy", [])

    if not unhealthy:
        return "[OK] Wszyscy agenci są zdrowi."

    lines: List[str] = []
    lines.append("!" * 60)
    lines.append("ALERTY HEALTH CHECK — NIEPRAWIDŁOWI AGENCI")
    lines.append("!" * 60)
    for ag in unhealthy:
        lines.append(f"  Agent: {ag.get('name', ag.get('id', '?'))}")
        lines.append(f"  Problem: {ag.get('issue', ag.get('error', 'Nieznany'))}")
        lines.append(f"  Ostatni check: {ag.get('last_check', 'N/D')}")
        lines.append("-" * 40)
    return "\n".join(lines)


def _table_agent_stats(data: Dict[str, Any]) -> str:
    """Formatuje statystyki orchestratora do postaci tabeli.

    Args:
        data: Słownik ze statystykami.

    Returns:
        Sformatowany ciąg znaków.
    """
    lines: List[str] = []
    lines.append("=" * 50)
    lines.append("STATYSTYKI ORCHESTRATORA")
    lines.append("=" * 50)
    for key, value in data.items():
        label = key.replace("_", " ").title()
        lines.append(f"  {label:<25} {value}")
    lines.append("=" * 50)
    return "\n".join(lines)


def _table_memory_results(data: Any) -> str:
    """Formatuje wyniki wyszukiwania pamięci do postaci tabeli.

    Args:
        data: Lista znalezionych przekonań lub słownik.

    Returns:
        Sformatowany ciąg znaków.
    """
    results: List[Dict[str, Any]] = []
    if isinstance(data, list):
        results = data
    elif isinstance(data, dict):
        results = data.get("results", [])

    if not results:
        return "Brak wyników."

    lines: List[str] = []
    lines.append("=" * 70)
    lines.append("WYNIKI WYSZUKIWANIA PAMIĘCI")
    lines.append("=" * 70)
    for idx, item in enumerate(results, 1):
        conf = item.get("confidence", "?")
        content = str(item.get("content", "?"))
        category = item.get("category", "?")
        lines.append(f"[{idx}] Confidence: {conf} | Kategoria: {category}")
        lines.append(textwrap.fill(content, width=66, initial_indent="    ", subsequent_indent="    "))
        lines.append("")
    lines.append("=" * 70)
    return "\n".join(lines)


def _table_memory_summary(data: Dict[str, Any]) -> str:
    """Formatuje podsumowanie pamięci do postaci tabeli.

    Args:
        data: Słownik z podsumowaniem pamięci.

    Returns:
        Sformatowany ciąg znaków.
    """
    lines: List[str] = []
    lines.append("=" * 50)
    lines.append("PODSUMOWANIE PAMIĘCI (BeliefMemory)")
    lines.append("=" * 50)
    for key, value in data.items():
        label = key.replace("_", " ").title()
        if isinstance(value, dict):
            lines.append(f"  {label}:")
            for sub_k, sub_v in value.items():
                lines.append(f"    {sub_k}: {sub_v}")
        else:
            lines.append(f"  {label:<25} {value}")
    lines.append("=" * 50)
    return "\n".join(lines)


def _table_system_stats(data: Dict[str, Any]) -> str:
    """Formatuje statystyki systemu do postaci tabeli.

    Args:
        data: Słownik ze statystykami systemu.

    Returns:
        Sformatowany ciąg znaków.
    """
    lines: List[str] = []
    lines.append("=" * 55)
    lines.append("KK1 CORE v2.0 — STATYSTYKI SYSTEMU")
    lines.append("=" * 55)
    lines.append(f"  Wersja:          {data.get('kk1_version', 'N/D')}")
    lines.append(f"  Sesje:           {data.get('session_count', 'N/D')}")
    lines.append("")

    for section in ["fuko", "orchestrator", "memory", "improvement"]:
        section_data = data.get(section)
        if section_data:
            lines.append(f"--- {section.upper()} ---")
            if isinstance(section_data, dict):
                for key, value in section_data.items():
                    label = key.replace("_", " ").title()
                    lines.append(f"  {label:<20} {value}")
            else:
                lines.append(f"  {section_data}")
            lines.append("")

    lines.append("=" * 55)
    return "\n".join(lines)


def _table_system_health(data: Dict[str, Any]) -> str:
    """Formatuje health check systemu do postaci tabeli.

    Args:
        data: Słownik z metrykami health check.

    Returns:
        Sformatowany ciąg znaków.
    """
    lines: List[str] = []
    lines.append("=" * 55)
    lines.append("KK1 CORE v2.0 — HEALTH CHECK")
    lines.append("=" * 55)

    status = data.get("status", "unknown")
    status_icon = "[OK]" if status == "healthy" else "[WARN]" if status == "degraded" else "[ERR]"
    lines.append(f"  Status: {status_icon} {status}")
    lines.append("")

    metrics = data.get("metrics", data)
    if isinstance(metrics, dict):
        for key, value in metrics.items():
            if key == "status":
                continue
            label = key.replace("_", " ").title()
            lines.append(f"  {label:<25} {value}")

    alerts = data.get("alerts", [])
    if alerts:
        lines.append("")
        lines.append("--- ALERTY ---")
        for alert in alerts:
            lines.append(f"  ! {alert}")

    lines.append("=" * 55)
    return "\n".join(lines)


def _table_process_result(data: Dict[str, Any]) -> str:
    """Formatuje wynik przetwarzania FUKO-FLOW do postaci tabeli.

    Args:
        data: Słownik z wynikami pipeline'u.

    Returns:
        Sformatowany ciąg znaków.
    """
    lines: List[str] = []
    lines.append("=" * 60)
    lines.append("KK1 CORE v2.0 — FUKO-FLOW PIPELINE")
    lines.append("=" * 60)

    intent = data.get("intent", {})
    if isinstance(intent, dict):
        lines.append("--- INTENCJA ---")
        for k, v in intent.items():
            lines.append(f"  {k}: {v}")
    else:
        lines.append(f"--- INTENCJA: {intent} ---")
    lines.append("")

    scoring = data.get("scoring", {})
    if isinstance(scoring, dict):
        lines.append("--- SCORING ---")
        for k, v in scoring.items():
            lines.append(f"  {k}: {v}")
    else:
        lines.append(f"--- SCORING: {scoring} ---")
    lines.append("")

    style = data.get("style", {})
    if isinstance(style, dict):
        lines.append("--- STYL ---")
        for k, v in style.items():
            lines.append(f"  {k}: {v}")
    else:
        lines.append(f"--- STYL: {style} ---")
    lines.append("")

    routing = data.get("routing", {})
    if isinstance(routing, dict):
        lines.append("--- ROUTING ---")
        for k, v in routing.items():
            lines.append(f"  {k}: {v}")
    else:
        lines.append(f"--- ROUTING: {routing} ---")
    lines.append("")

    validation = data.get("validation", {})
    if isinstance(validation, dict):
        lines.append("--- WALIDACJA ---")
        for k, v in validation.items():
            lines.append(f"  {k}: {v}")
    else:
        lines.append(f"--- WALIDACJA: {validation} ---")
    lines.append("")

    output_text = data.get("output")
    if output_text is not None:
        lines.append("--- OUTPUT ---")
        lines.append(textwrap.indent(str(output_text), "  "))
        lines.append("")

    lines.append("=" * 60)
    return "\n".join(lines)


def _table_improvement(data: Dict[str, Any]) -> str:
    """Formatuje wynik cyklu ulepszania do postaci tabeli.

    Args:
        data: Słownik z wynikami.

    Returns:
        Sformatowany ciąg znaków.
    """
    lines: List[str] = []
    lines.append("=" * 50)
    lines.append("AUTO-ULEPSZANIE — WYNIK")
    lines.append("=" * 50)
    for key, value in data.items():
        label = key.replace("_", " ").title()
        if isinstance(value, dict):
            lines.append(f"  {label}:")
            for sub_k, sub_v in value.items():
                lines.append(f"    {sub_k}: {sub_v}")
        elif isinstance(value, list):
            lines.append(f"  {label}:")
            for item in value:
                lines.append(f"    - {item}")
        else:
            lines.append(f"  {label:<25} {value}")
    lines.append("=" * 50)
    return "\n".join(lines)


def _table_config(data: Any) -> str:
    """Formatuje konfigurację do postaci tabeli.

    Args:
        data: Słownik z konfiguracją lub ciąg znaków (ścieżka).

    Returns:
        Sformatowany ciąg znaków.
    """
    if isinstance(data, str):
        return f"Ścieżka konfiguracji:\n  {data}"
    if isinstance(data, dict):
        lines: List[str] = []
        lines.append("=" * 50)
        lines.append("KONFIGURACJA KK1 CORE v2.0")
        lines.append("=" * 50)
        for key, value in data.items():
            label = key.replace("_", " ").title()
            if isinstance(value, dict):
                lines.append(f"  {label}:")
                for sub_k, sub_v in value.items():
                    lines.append(f"    {sub_k}: {sub_v}")
            else:
                lines.append(f"  {label:<25} {value}")
        lines.append("=" * 50)
        return "\n".join(lines)
    return str(data)


# --- Inicjalizacja kernela ---


def _init_kernel(db_dir: Optional[str] = None) -> Any:
    """Inicjalizuje kernel KarolCoreV2.

    Args:
        db_dir: Opcjonalna ścieżka do katalogu bazy danych.

    Returns:
        Instancja KarolCoreV2.

    Raises:
        ImportError: Gdy nie można zaimportować modułu kernela.
        RuntimeError: Gdy inicjalizacja się nie powiedzie.
    """
    try:
        from modules import KarolCoreV2  # type: ignore[import-untyped]
    except ImportError as exc:
        logger.error("Nie można zaimportować KarolCoreV2: %s", exc)
        raise ImportError(
            "Nie można zaimportować KarolCoreV2. "
            "Upewnij się, że katalog modules/ jest dostępny i zawiera integrator.py."
        ) from exc

    try:
        kernel = KarolCoreV2(db_dir=db_dir)
    except Exception as exc:
        logger.error("Błąd inicjalizacji KarolCoreV2: %s", exc)
        raise RuntimeError(f"Błąd inicjalizacji kernela: {exc}") from exc

    return kernel


# --- Argument parser ---


def _build_parser() -> argparse.ArgumentParser:
    """Buduje główny parser argumentów z subparserami.

    Wspólna opcja `--format` jest propagowana do wszystkich subparserów
    poprzez mechanizm `parents`, co pozwala na elastyczne pozycjonowanie
    argumentu w linii komend (przed lub po nazwie komendy).

    Returns:
        Skonfigurowany parser argparse.
    """
    # Wspólny parser z opcją --format (używany przez wszystkie subparsery)
    format_parent = argparse.ArgumentParser(add_help=False)
    format_parent.add_argument(
        "--format",
        dest="cmd_format",
        type=str,
        choices=["json", "yaml", "table"],
        default=None,
        help="Format wyjścia (domyślnie: json, nadpisuje globalną opcję).",
    )

    parser = argparse.ArgumentParser(
        prog="kk1",
        description="KK1 Core v2.0 — modułowy system poznawczo-strategiczny.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Przykłady użycia:
              kk1.py process "Zoptymalizuj strategię marketingową"
              kk1.py dashboard --format table
              kk1.py agents list
              kk1.py agents health
              kk1.py memory search "strategia" --top 5
              kk1.py memory store "Kluczowa decyzja" --confidence 0.95
              kk1.py improve cycle
              kk1.py system stats
              kk1.py config show
              kk1.py protocol init-layer W4
              kk1.py protocol state-dump
              kk1.py protocol execute action_001 --params '{"key": "val"}'
        """),
    )

    # Globalne opcje
    parser.add_argument(
        "--db-dir",
        type=str,
        default=None,
        help="Ścieżka do katalogu bazy danych (domyślnie: ~/.kk1-core-v2).",
    )
    parser.add_argument(
        "--format",
        type=str,
        choices=["json", "yaml", "table"],
        default="json",
        help="Format wyjścia (domyślnie: json).",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        default=False,
        help="Tryb gadatliwy — więcej logów.",
    )

    subparsers = parser.add_subparsers(dest="command", help="Dostępne komendy.")

    # --- 1. process ---
    cmd_process = subparsers.add_parser(
        "process",
        parents=[format_parent],
        help="Przetwarza input przez pipeline FUKO-FLOW.",
        description="Przetwarza tekst użytkownika przez pełny pipeline FUKO-FLOW.",
    )
    cmd_process.add_argument(
        "text",
        type=str,
        help='Tekst do przetworzenia (np. "Zoptymalizuj strategię").',
    )

    # --- 2. dashboard ---
    cmd_dashboard = subparsers.add_parser(
        "dashboard",
        parents=[format_parent],
        help="Wyświetla dashboard systemu.",
        description="Wyświetla dashboard z 5 panelami lub pojedynczy panel.",
    )
    cmd_dashboard.add_argument(
        "--panel",
        type=str,
        choices=["agents", "decisions", "health", "beliefs", "dependencies"],
        default=None,
        help="Wyświetl pojedynczy panel zamiast pełnego dashboardu.",
    )

    # --- 3. agents ---
    cmd_agents = subparsers.add_parser(
        "agents",
        parents=[format_parent],
        help="Zarządzanie agentami systemu.",
        description="Komendy do zarządzania 47 agentami systemu KK1.",
    )
    agents_sub = cmd_agents.add_subparsers(dest="agents_cmd", help="Podkomendy.")

    # agents list
    agents_sub.add_parser(
        "list",
        parents=[format_parent],
        help="Lista wszystkich 47 agentów.",
    )

    # agents health
    agents_sub.add_parser(
        "health",
        parents=[format_parent],
        help="Health check agentów.",
    )

    # agents stats
    agents_sub.add_parser(
        "stats",
        parents=[format_parent],
        help="Statystyki orchestratora.",
    )

    # agents task
    cmd_task = agents_sub.add_parser(
        "task",
        parents=[format_parent],
        help="Tworzy nowe zadanie.",
    )
    cmd_task.add_argument("title", type=str, help="Tytuł zadania.")
    cmd_task.add_argument("description", type=str, help="Opis zadania.")
    cmd_task.add_argument(
        "--agent",
        type=str,
        default="@ceo",
        help="ID agenta (domyślnie: @ceo).",
    )
    cmd_task.add_argument(
        "--priority",
        type=str,
        choices=["p0", "p1", "p2", "p3"],
        default="p2",
        help="Priorytet zadania (domyślnie: p2).",
    )

    # --- 4. memory ---
    cmd_memory = subparsers.add_parser(
        "memory",
        parents=[format_parent],
        help="Operacje na pamięci (BeliefMemory).",
        description="Zapis, wyszukiwanie, eksport i podsumowanie pamięci.",
    )
    memory_sub = cmd_memory.add_subparsers(dest="memory_cmd", help="Podkomendy.")

    # memory store
    cmd_mstore = memory_sub.add_parser(
        "store",
        parents=[format_parent],
        help="Zapisuje przekonanie.",
    )
    cmd_mstore.add_argument("content", type=str, help="Treść przekonania.")
    cmd_mstore.add_argument(
        "--confidence",
        type=float,
        default=0.8,
        help="Poziom pewności 0.0–1.0 (domyślnie: 0.8).",
    )
    cmd_mstore.add_argument(
        "--category",
        type=str,
        default="general",
        help="Kategoria przekonania (domyślnie: general).",
    )
    cmd_mstore.add_argument(
        "--tags",
        type=str,
        default=None,
        help='Tagi oddzielone przecinkami (np. "strategia,ważne").',
    )

    # memory search
    cmd_msearch = memory_sub.add_parser(
        "search",
        parents=[format_parent],
        help="Wyszukuje w pamięci.",
    )
    cmd_msearch.add_argument("query", type=str, help="Zapytanie wyszukiwarki.")
    cmd_msearch.add_argument(
        "--top",
        type=int,
        default=5,
        help="Maksymalna liczba wyników (domyślnie: 5).",
    )
    cmd_msearch.add_argument(
        "--min-confidence",
        type=float,
        default=0.3,
        help="Minimalna pewność wyników (domyślnie: 0.3).",
    )

    # memory emotion
    cmd_memotion = memory_sub.add_parser(
        "emotion",
        parents=[format_parent],
        help="Zapisuje emocję.",
    )
    cmd_memotion.add_argument("trigger", type=str, help="Wyzwalacz emocji.")
    cmd_memotion.add_argument("emotion", type=str, help="Nazwa emocji.")
    cmd_memotion.add_argument(
        "--intensity",
        type=int,
        default=5,
        help="Intensywność 1–10 (domyślnie: 5).",
    )
    cmd_memotion.add_argument(
        "--context",
        type=str,
        default="",
        help="Kontekst sytuacji.",
    )

    # memory export
    cmd_mexport = memory_sub.add_parser(
        "export",
        parents=[format_parent],
        help="Eksportuje pamięć do markdown.",
    )
    cmd_mexport.add_argument(
        "--output",
        type=str,
        default=None,
        help="Ścieżka do pliku wyjściowego (domyślnie: auto-generowana).",
    )

    # memory summary
    memory_sub.add_parser(
        "summary",
        parents=[format_parent],
        help="Podsumowanie pamięci.",
    )

    # --- 5. improve ---
    cmd_improve = subparsers.add_parser(
        "improve",
        parents=[format_parent],
        help="Auto-ulepszanie systemu.",
        description="Cykle auto-optymalizacji i statystyki.",
    )
    improve_sub = cmd_improve.add_subparsers(dest="improve_cmd", help="Podkomendy.")

    # improve cycle
    improve_sub.add_parser(
        "cycle",
        parents=[format_parent],
        help="Uruchamia pełny cykl ulepszania.",
    )

    # improve stats
    improve_sub.add_parser(
        "stats",
        parents=[format_parent],
        help="Statystyki ulepszania.",
    )

    # --- 6. system ---
    cmd_system = subparsers.add_parser(
        "system",
        parents=[format_parent],
        help="Informacje o systemie.",
        description="Statystyki, health check i wersja systemu.",
    )
    system_sub = cmd_system.add_subparsers(dest="system_cmd", help="Podkomendy.")

    # system stats
    system_sub.add_parser(
        "stats",
        parents=[format_parent],
        help="Pełne statystyki systemu.",
    )

    # system health
    system_sub.add_parser(
        "health",
        parents=[format_parent],
        help="Health check systemu.",
    )

    # system version
    system_sub.add_parser(
        "version",
        parents=[format_parent],
        help="Wersja systemu.",
    )

    # --- 7. config ---
    cmd_config = subparsers.add_parser(
        "config",
        parents=[format_parent],
        help="Zarządzanie konfiguracją.",
        description="Wyświetlanie konfiguracji i ścieżki.",
    )
    config_sub = cmd_config.add_subparsers(dest="config_cmd", help="Podkomendy.")

    # config show
    config_sub.add_parser(
        "show",
        parents=[format_parent],
        help="Wyświetla konfigurację.",
    )

    # config path
    config_sub.add_parser(
        "path",
        parents=[format_parent],
        help="Ścieżka do pliku konfiguracyjnego.",
    )

    # --- 8. protocol ---
    cmd_protocol = subparsers.add_parser(
        "protocol",
        parents=[format_parent],
        help="Protokół KK1 Architecture Initialization.",
        description="Komendy protokołowe: init-layer, inject-context, state-dump, execute, checkpoint, checkpoint-list, system-graph, friction, open-loops.",
    )
    protocol_sub = cmd_protocol.add_subparsers(dest="protocol_cmd", help="Podkomendy.")

    # protocol init-layer
    cmd_init = protocol_sub.add_parser("init-layer", parents=[format_parent])
    cmd_init.add_argument("layer", choices=["W0", "W1", "W2", "W3", "W4", "W5", "W6"])

    # protocol inject-context
    cmd_inject = protocol_sub.add_parser("inject-context", parents=[format_parent])
    cmd_inject.add_argument("node", type=str)
    cmd_inject.add_argument("content", type=str)
    cmd_inject.add_argument("--source", type=str, default="manual")

    # protocol state-dump
    protocol_sub.add_parser("state-dump", parents=[format_parent])

    # protocol execute
    cmd_exec = protocol_sub.add_parser("execute", parents=[format_parent])
    cmd_exec.add_argument("action_id", type=str)
    cmd_exec.add_argument("--params", type=str, default="{}")

    # protocol checkpoint
    cmd_ckpt = protocol_sub.add_parser("checkpoint", parents=[format_parent])
    cmd_ckpt.add_argument("--label", type=str, default="")

    # protocol checkpoint-list
    protocol_sub.add_parser("checkpoint-list", parents=[format_parent])

    # protocol system-graph
    protocol_sub.add_parser("system-graph", parents=[format_parent])

    # protocol friction
    protocol_sub.add_parser("friction", parents=[format_parent])

    # protocol open-loops
    protocol_sub.add_parser("open-loops", parents=[format_parent])

    # --- 9. ingest ---
    cmd_ingest = subparsers.add_parser(
        "ingest",
        parents=[format_parent],
        help="Ingestia danych przez W0 (webhook, text, audio, markdown).",
        description="Komendy do ingestii i normalizacji danych wejściowych przez moduł W0.",
    )
    ingest_sub = cmd_ingest.add_subparsers(dest="ingest_cmd", help="Podkomendy.")

    # ingest text
    cmd_itext = ingest_sub.add_parser(
        "text",
        parents=[format_parent],
        help="Ingestia surowego tekstu.",
    )
    cmd_itext.add_argument("text", type=str, help="Tekst do ingestii.")
    cmd_itext.add_argument(
        "--source",
        type=str,
        default="user",
        help="Źródło danych (domyślnie: user).",
    )

    # ingest audio
    cmd_iaudio = ingest_sub.add_parser(
        "audio",
        parents=[format_parent],
        help="Ingestia transkrypcji audio.",
    )
    cmd_iaudio.add_argument("transcript", type=str, help="Transkrypcja audio.")

    # ingest markdown
    cmd_imd = ingest_sub.add_parser(
        "markdown",
        parents=[format_parent],
        help="Ingestia treści markdown.",
    )
    cmd_imd.add_argument("content", type=str, help="Treść markdown.")

    # ingest webhook
    cmd_iweb = ingest_sub.add_parser(
        "webhook",
        parents=[format_parent],
        help="Ingestia payloadu webhooka.",
    )
    cmd_iweb.add_argument(
        "--payload",
        type=str,
        required=True,
        help='Payload JSON (np. \'{"key":"val"}\').',
    )
    cmd_iweb.add_argument(
        "--source",
        type=str,
        default="webhook",
        help="Źródło webhooka (domyślnie: webhook, np. slack).",
    )

    # --- 10. identity ---
    cmd_identity = subparsers.add_parser(
        "identity",
        parents=[format_parent],
        help="Silnik tożsamościowy W1 (DNA, manifest, ocena).",
        description="Komendy do oceny strategicznej i zarządzania tożsamością systemu.",
    )
    identity_sub = cmd_identity.add_subparsers(dest="identity_cmd", help="Podkomendy.")

    # identity evaluate
    cmd_ieval = identity_sub.add_parser(
        "evaluate",
        parents=[format_parent],
        help="Ocenia tekst przez W1 (alignment + klasyfikacja).",
    )
    cmd_ieval.add_argument("text", type=str, help="Tekst do oceny.")

    # identity dna
    identity_sub.add_parser(
        "dna",
        parents=[format_parent],
        help="Wyświetla Strategic DNA Matrix.",
    )

    # identity manifest
    identity_sub.add_parser(
        "manifest",
        parents=[format_parent],
        help="Wyświetla pełny manifest Karol-Core.",
    )

    # identity stats
    identity_sub.add_parser(
        "stats",
        parents=[format_parent],
        help="Statystyki klasyfikacji tożsamościowej.",
    )

    return parser


# --- Handlery komend ---


def _cmd_process(args: argparse.Namespace) -> int:
    """Handler komendy 'process'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    logger.info("Przetwarzanie inputu: %s", args.text)

    try:
        kernel = _init_kernel(args.db_dir)
        result: Dict[str, Any] = kernel.process(args.text)

        output = format_output(result, args.format, _table_process_result)
        print(output)
        return 0

    except Exception as exc:
        logger.error("Błąd przetwarzania: %s", exc)
        print(f"[BŁĄD] Nie udało się przetworzyć inputu: {exc}", file=sys.stderr)
        return 1


def _cmd_dashboard(args: argparse.Namespace) -> int:
    """Handler komendy 'dashboard'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    logger.info("Pobieranie dashboardu (panel=%s)", args.panel)

    try:
        kernel = _init_kernel(args.db_dir)

        if args.panel:
            full = kernel.get_dashboard()
            panel_data = full.get(args.panel, {})
            result: Dict[str, Any] = {args.panel: panel_data}
        else:
            result = kernel.get_dashboard()

        output = format_output(result, args.format, _table_dashboard)
        print(output)
        return 0

    except Exception as exc:
        logger.error("Błąd dashboardu: %s", exc)
        print(f"[BŁĄD] Nie udało się pobrać dashboardu: {exc}", file=sys.stderr)
        return 1


def _cmd_agents(args: argparse.Namespace) -> int:
    """Handler komendy 'agents' z podkomendami.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    subcmd = args.agents_cmd
    logger.info("Komenda agents: %s", subcmd)

    if subcmd is None:
        print("[BŁĄD] Brak podkomendy. Użyj: list, health, stats, task", file=sys.stderr)
        return 1

    try:
        if subcmd == "list":
            return _cmd_agents_list(args)
        elif subcmd == "health":
            return _cmd_agents_health(args)
        elif subcmd == "stats":
            return _cmd_agents_stats(args)
        elif subcmd == "task":
            return _cmd_agents_task(args)
        else:
            print(f"[BŁĄD] Nieznana podkomenda: {subcmd}", file=sys.stderr)
            return 1

    except Exception as exc:
        logger.error("Błąd komendy agents %s: %s", subcmd, exc)
        print(f"[BŁĄD] Nie udało się wykonać komendy agents {subcmd}: {exc}", file=sys.stderr)
        return 1


def _cmd_agents_list(args: argparse.Namespace) -> int:
    """Handler podkomendy 'agents list'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    kernel = _init_kernel(args.db_dir)
    agent_map = kernel.get_agent_map()
    nodes = agent_map.get("nodes", [])

    output = format_output(nodes, args.format, _table_agents_list)
    print(output)
    return 0


def _cmd_agents_health(args: argparse.Namespace) -> int:
    """Handler podkomendy 'agents health'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    kernel = _init_kernel(args.db_dir)
    health = kernel.get_health()
    unhealthy = health.get("unhealthy_agents", health.get("alerts", []))

    output = format_output(unhealthy, args.format, _table_agent_health)
    print(output)
    return 0


def _cmd_agents_stats(args: argparse.Namespace) -> int:
    """Handler podkomendy 'agents stats'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    kernel = _init_kernel(args.db_dir)
    stats = kernel.get_system_stats()
    orch_stats = stats.get("orchestrator", {})

    output = format_output(orch_stats, args.format, _table_agent_stats)
    print(output)
    return 0


def _cmd_agents_task(args: argparse.Namespace) -> int:
    """Handler podkomendy 'agents task'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    from modules.agent_orchestrator import AgentOrchestrator  # type: ignore[import-untyped]

    kernel = _init_kernel(args.db_dir)
    orchestrator = AgentOrchestrator()

    task_id = orchestrator.create_task(
        title=args.title,
        description=args.description,
        agent_id=args.agent,
        priority=args.priority,
    )

    result: Dict[str, Any] = {
        "status": "created",
        "task_id": task_id,
        "agent": args.agent,
        "priority": args.priority,
        "title": args.title,
    }

    output = format_output(result, args.format)
    print(output)
    return 0


def _cmd_memory(args: argparse.Namespace) -> int:
    """Handler komendy 'memory' z podkomendami.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    subcmd = args.memory_cmd
    logger.info("Komenda memory: %s", subcmd)

    if subcmd is None:
        print(
            "[BŁĄD] Brak podkomendy. Użyj: store, search, emotion, export, summary",
            file=sys.stderr,
        )
        return 1

    try:
        if subcmd == "store":
            return _cmd_memory_store(args)
        elif subcmd == "search":
            return _cmd_memory_search(args)
        elif subcmd == "emotion":
            return _cmd_memory_emotion(args)
        elif subcmd == "export":
            return _cmd_memory_export(args)
        elif subcmd == "summary":
            return _cmd_memory_summary(args)
        else:
            print(f"[BŁĄD] Nieznana podkomenda: {subcmd}", file=sys.stderr)
            return 1

    except Exception as exc:
        logger.error("Błąd komendy memory %s: %s", subcmd, exc)
        print(f"[BŁĄD] Nie udało się wykonać komendy memory {subcmd}: {exc}", file=sys.stderr)
        return 1


def _cmd_memory_store(args: argparse.Namespace) -> int:
    """Handler podkomendy 'memory store'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    import os  # lokalny import dla izolacji
    from modules.belief_memory import BeliefMemory  # type: ignore[import-untyped]

    db_dir = args.db_dir or os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
    db_path = os.path.join(db_dir, "belief_memory.db")
    memory = BeliefMemory(db_path=db_path)
    tags = [t.strip() for t in args.tags.split(",")] if args.tags else None

    belief_id = memory.store_belief(
        content=args.content,
        confidence=args.confidence,
        source="cli",
        category=args.category,
        tags=tags,
    )

    result: Dict[str, Any] = {
        "status": "stored",
        "belief_id": belief_id,
        "confidence": args.confidence,
        "category": args.category,
    }

    output = format_output(result, args.format)
    print(output)
    return 0


def _cmd_memory_search(args: argparse.Namespace) -> int:
    """Handler podkomendy 'memory search'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    import os
    from modules.belief_memory import BeliefMemory  # type: ignore[import-untyped]

    db_dir = args.db_dir or os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
    db_path = os.path.join(db_dir, "belief_memory.db")
    memory = BeliefMemory(db_path=db_path)
    results = memory.retrieve(
        query=args.query,
        top_k=args.top,
        min_confidence=args.min_confidence,
    )

    output = format_output(results, args.format, _table_memory_results)
    print(output)
    return 0


def _cmd_memory_emotion(args: argparse.Namespace) -> int:
    """Handler podkomendy 'memory emotion'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    import os
    from modules.belief_memory import BeliefMemory  # type: ignore[import-untyped]

    db_dir = args.db_dir or os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
    db_path = os.path.join(db_dir, "belief_memory.db")
    memory = BeliefMemory(db_path=db_path)
    memory.store_emotion(
        trigger=args.trigger,
        emotion=args.emotion,
        intensity=args.intensity,
        context=args.context,
    )

    result: Dict[str, Any] = {
        "status": "stored",
        "type": "emotion",
        "trigger": args.trigger,
        "emotion": args.emotion,
        "intensity": args.intensity,
    }

    output = format_output(result, args.format)
    print(output)
    return 0


def _cmd_memory_export(args: argparse.Namespace) -> int:
    """Handler podkomendy 'memory export'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    kernel = _init_kernel(args.db_dir)
    filepath = kernel.export_memory(filepath=args.output)

    result: Dict[str, Any] = {
        "status": "exported",
        "filepath": filepath,
    }

    output = format_output(result, args.format)
    print(output)
    return 0


def _cmd_memory_summary(args: argparse.Namespace) -> int:
    """Handler podkomendy 'memory summary'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    import os
    from modules.belief_memory import BeliefMemory  # type: ignore[import-untyped]

    db_dir = args.db_dir or os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
    db_path = os.path.join(db_dir, "belief_memory.db")
    memory = BeliefMemory(db_path=db_path)
    summary = memory.get_memory_summary()

    output = format_output(summary, args.format, _table_memory_summary)
    print(output)
    return 0


def _cmd_improve(args: argparse.Namespace) -> int:
    """Handler komendy 'improve' z podkomendami.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    subcmd = args.improve_cmd
    logger.info("Komenda improve: %s", subcmd)

    if subcmd is None:
        print("[BŁĄD] Brak podkomendy. Użyj: cycle, stats", file=sys.stderr)
        return 1

    try:
        if subcmd == "cycle":
            return _cmd_improve_cycle(args)
        elif subcmd == "stats":
            return _cmd_improve_stats(args)
        else:
            print(f"[BŁĄD] Nieznana podkomenda: {subcmd}", file=sys.stderr)
            return 1

    except Exception as exc:
        logger.error("Błąd komendy improve %s: %s", subcmd, exc)
        print(f"[BŁĄD] Nie udało się wykonać komendy improve {subcmd}: {exc}", file=sys.stderr)
        return 1


def _cmd_improve_cycle(args: argparse.Namespace) -> int:
    """Handler podkomendy 'improve cycle'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    kernel = _init_kernel(args.db_dir)
    result = kernel.run_improvement_cycle()

    output = format_output(result, args.format, _table_improvement)
    print(output)
    return 0


def _cmd_improve_stats(args: argparse.Namespace) -> int:
    """Handler podkomendy 'improve stats'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    kernel = _init_kernel(args.db_dir)
    stats = kernel.get_system_stats()
    improvement_stats = stats.get("improvement", {})

    output = format_output(improvement_stats, args.format, _table_improvement)
    print(output)
    return 0


def _cmd_system(args: argparse.Namespace) -> int:
    """Handler komendy 'system' z podkomendami.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    subcmd = args.system_cmd
    logger.info("Komenda system: %s", subcmd)

    if subcmd is None:
        print("[BŁĄD] Brak podkomendy. Użyj: stats, health, version", file=sys.stderr)
        return 1

    try:
        if subcmd == "stats":
            return _cmd_system_stats(args)
        elif subcmd == "health":
            return _cmd_system_health(args)
        elif subcmd == "version":
            return _cmd_system_version(args)
        else:
            print(f"[BŁĄD] Nieznana podkomenda: {subcmd}", file=sys.stderr)
            return 1

    except Exception as exc:
        logger.error("Błąd komendy system %s: %s", subcmd, exc)
        print(f"[BŁĄD] Nie udało się wykonać komendy system {subcmd}: {exc}", file=sys.stderr)
        return 1


def _cmd_system_stats(args: argparse.Namespace) -> int:
    """Handler podkomendy 'system stats'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    kernel = _init_kernel(args.db_dir)
    stats = kernel.get_system_stats()

    output = format_output(stats, args.format, _table_system_stats)
    print(output)
    return 0


def _cmd_system_health(args: argparse.Namespace) -> int:
    """Handler podkomendy 'system health'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    kernel = _init_kernel(args.db_dir)
    health = kernel.get_health()

    output = format_output(health, args.format, _table_system_health)
    print(output)
    return 0


def _table_version(data: Dict[str, Any]) -> str:
    """Formatuje informacje o wersji do postaci tabeli.

    Args:
        data: Słownik z danymi wersji.

    Returns:
        Sformatowany ciąg znaków.
    """
    lines: List[str] = []
    lines.append("=" * 45)
    lines.append("KK1 CORE v2.0 — WERSJA")
    lines.append("=" * 45)
    lines.append(f"  Wersja KK1:     {data.get('kk1_version', 'N/D')}")
    lines.append(f"  Wersja Python:  {data.get('python_version', 'N/D')}")
    lines.append(f"  Platforma:      {data.get('platform', 'N/D')}")
    lines.append("=" * 45)
    return "\n".join(lines)


def _cmd_system_version(args: argparse.Namespace) -> int:
    """Handler podkomendy 'system version'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    result: Dict[str, Any] = {
        "kk1_version": VERSION,
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "platform": sys.platform,
    }

    output = format_output(result, args.format, _table_version)
    print(output)
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    """Handler komendy 'config' z podkomendami.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    subcmd = args.config_cmd
    logger.info("Komenda config: %s", subcmd)

    if subcmd is None:
        print("[BŁĄD] Brak podkomendy. Użyj: show, path", file=sys.stderr)
        return 1

    try:
        if subcmd == "show":
            return _cmd_config_show(args)
        elif subcmd == "path":
            return _cmd_config_path(args)
        else:
            print(f"[BŁĄD] Nieznana podkomenda: {subcmd}", file=sys.stderr)
            return 1

    except Exception as exc:
        logger.error("Błąd komendy config %s: %s", subcmd, exc)
        print(f"[BŁĄD] Nie udało się wykonać komendy config {subcmd}: {exc}", file=sys.stderr)
        return 1


def _cmd_config_show(args: argparse.Namespace) -> int:
    """Handler podkomendy 'config show'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    db_dir = args.db_dir or DEFAULT_DB_DIR
    config_path = os.path.join(db_dir, CONFIG_FILENAME)

    if os.path.isfile(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            raw_content = f.read()

        # Próba parsowania YAML
        yaml_mod = _try_yaml()
        if yaml_mod is not None:
            try:
                config_data = yaml_mod.safe_load(raw_content) or {}
            except Exception:
                config_data = {"_raw": raw_content}
        else:
            # Fallback — próba parsowania jako prosty format key=value
            config_data = {"_file_path": config_path, "_raw_content": raw_content}
    else:
        config_data = {
            "_file_path": config_path,
            "_status": "nie znaleziono",
            "db_dir": db_dir,
            "default_db_dir": DEFAULT_DB_DIR,
        }

    output = format_output(config_data, args.format, _table_config)
    print(output)
    return 0


def _cmd_config_path(args: argparse.Namespace) -> int:
    """Handler podkomendy 'config path'.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    db_dir = args.db_dir or DEFAULT_DB_DIR
    config_path = os.path.join(db_dir, CONFIG_FILENAME)

    result: Dict[str, Any] = {
        "config_path": config_path,
        "db_dir": db_dir,
        "exists": os.path.isfile(config_path),
    }

    output = format_output(result, args.format, _table_config)
    print(output)
    return 0


def _cmd_protocol(args: argparse.Namespace) -> int:
    """Handler komendy 'protocol' z podkomendami.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    db_dir = args.db_dir or os.path.join(os.path.expanduser("~"), ".kk1-core-v2")

    if ProtocolEngine is None:
        print("[BŁĄD] Moduł ProtocolEngine niedostępny.", file=sys.stderr)
        return 1

    engine = ProtocolEngine()
    subcmd = args.protocol_cmd

    if subcmd is None:
        print(
            "[BŁĄD] Brak podkomendy. Użyj: init-layer, inject-context, state-dump, "
            "execute, checkpoint, checkpoint-list, system-graph, friction, open-loops",
            file=sys.stderr,
        )
        return 1

    try:
        if subcmd == "init-layer":
            result = engine.init_layer(args.layer)
        elif subcmd == "inject-context":
            result = engine.inject_context(args.node, args.content, args.source)
        elif subcmd == "state-dump":
            result = engine.state_dump()
        elif subcmd == "execute":
            params = json.loads(args.params)
            result = engine.execute(args.action_id, params)
        elif subcmd == "checkpoint":
            if CheckpointManager is None:
                print("[BŁĄD] Moduł CheckpointManager niedostępny.", file=sys.stderr)
                return 1
            ckpt_mgr = CheckpointManager(db_dir=db_dir)
            checkpoint = ckpt_mgr.create(label=args.label)
            result = {"status": "created", "checkpoint": vars(checkpoint)}
        elif subcmd == "checkpoint-list":
            if CheckpointManager is None:
                print("[BŁĄD] Moduł CheckpointManager niedostępny.", file=sys.stderr)
                return 1
            ckpt_mgr = CheckpointManager(db_dir=db_dir)
            checkpoints = ckpt_mgr.list_checkpoints()
            result = {"checkpoints": [vars(c) for c in checkpoints]}
        elif subcmd == "system-graph":
            result = engine.get_system_graph()
        elif subcmd == "friction":
            result = engine.get_friction_vectors()
        elif subcmd == "open-loops":
            result = engine.get_open_loops()
        else:
            print(
                "Dostępne subkomendy: init-layer, inject-context, state-dump, "
                "execute, checkpoint, checkpoint-list, system-graph, friction, open-loops"
            )
            return 1

        print(format_output(result, args.format))
        return 0

    except Exception as exc:
        logger.error("Błąd komendy protocol %s: %s", subcmd, exc)
        print(f"[BŁĄD] Nie udało się wykonać komendy protocol {subcmd}: {exc}", file=sys.stderr)
        return 1


# --- Główna funkcja ---


# --- Handlery komend: ingest ---


def _cmd_ingest(args: argparse.Namespace) -> int:
    """Handler komendy 'ingest' z podkomendami.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    subcmd = args.ingest_cmd
    logger.info("Komenda ingest: %s", subcmd)

    if subcmd is None:
        print("[BŁĄD] Brak podkomendy. Użyj: text, audio, markdown, webhook",
              file=sys.stderr)
        return 1

    try:
        if subcmd == "text":
            return _cmd_ingest_text(args)
        elif subcmd == "audio":
            return _cmd_ingest_audio(args)
        elif subcmd == "markdown":
            return _cmd_ingest_markdown(args)
        elif subcmd == "webhook":
            return _cmd_ingest_webhook(args)
        else:
            print(f"[BŁĄD] Nieznana podkomenda: {subcmd}", file=sys.stderr)
            return 1
    except Exception as exc:
        logger.error("Błąd komendy ingest %s: %s", subcmd, exc)
        print(f"[BŁĄD] Nie udało się wykonać komendy ingest {subcmd}: {exc}",
              file=sys.stderr)
        return 1


def _ingested_to_dict(ingested: Any) -> Dict[str, Any]:
    """Serializuje IngestedData do słownika."""
    if ingested is None:
        return {}
    if hasattr(ingested, "__dataclass_fields__"):
        result: Dict[str, Any] = {}
        for fn in ingested.__dataclass_fields__:
            val = getattr(ingested, fn, None)
            if hasattr(val, "value"):
                result[fn] = val.value
            elif hasattr(val, "__dataclass_fields__"):
                result[fn] = _ingested_to_dict(val)
            else:
                result[fn] = val
        return result
    return dict(ingested) if isinstance(ingested, dict) else {"_repr": str(ingested)}


def _identity_to_dict(identity: Any) -> Dict[str, Any]:
    """Serializuje IdentityResult do słownika."""
    if identity is None:
        return {}
    if hasattr(identity, "__dataclass_fields__"):
        result: Dict[str, Any] = {}
        for fn in identity.__dataclass_fields__:
            val = getattr(identity, fn, None)
            if hasattr(val, "value"):
                result[fn] = val.value
            elif isinstance(val, (list, dict, str, int, float, bool, type(None))):
                result[fn] = val
            else:
                result[fn] = str(val)
        return result
    return dict(identity) if isinstance(identity, dict) else {"_repr": str(identity)}


def _table_ingestion(data: Dict[str, Any]) -> str:
    """Formatuje wynik ingestii do tabeli."""
    lines: List[str] = []
    lines.append("=" * 60)
    lines.append("KK1 CORE v2.0 — INGESTIA DANYCH (W0)")
    lines.append("=" * 60)
    w0 = data.get("w0", data)
    for key, value in w0.items():
        if key == "metadata" and isinstance(value, dict):
            lines.append(f"  {key}:")
            for mk, mv in value.items():
                lines.append(f"    {mk}: {mv}")
        else:
            label = key.replace("_", " ").title()
            val_str = str(value) if not isinstance(value, dict) else json.dumps(value, indent=2, ensure_ascii=False)
            lines.append(f"  {label:<25} {val_str}")
    lines.append("=" * 60)
    return "\n".join(lines)


def _table_identity(data: Dict[str, Any]) -> str:
    """Formatuje wynik oceny tożsamościowej do tabeli."""
    lines: List[str] = []
    lines.append("=" * 60)
    lines.append("KK1 CORE v2.0 — TOŻSAMOŚĆ (W1)")
    lines.append("=" * 60)
    for key, value in data.items():
        if key == "dna_match_details" and isinstance(value, dict):
            lines.append("  DNA Match Details:")
            for dk, dv in value.items():
                lines.append(f"    {dk}: {dv}")
        elif key == "manifest_trace" and isinstance(value, list):
            lines.append("  Manifest Trace:")
            for item in value:
                lines.append(f"    - {item}")
        elif key == "enriched_context" and isinstance(value, dict):
            lines.append("  Enriched Context:")
            for ck, cv in value.items():
                lines.append(f"    {ck}: {cv}")
        else:
            label = key.replace("_", " ").title()
            val_str = str(value) if not isinstance(value, (dict, list)) else json.dumps(value, indent=2, ensure_ascii=False)
            lines.append(f"  {label:<25} {val_str}")
    lines.append("=" * 60)
    return "\n".join(lines)


def _cmd_ingest_text(args: argparse.Namespace) -> int:
    """Handler podkomendy 'ingest text'."""
    db_dir = args.db_dir or DEFAULT_DB_DIR
    result: Dict[str, Any] = {"source": args.source, "input_length": len(args.text)}

    if DataIngestionEngine is not None:
        try:
            engine = DataIngestionEngine(db_path=db_dir)
            ingested = engine.normalize_raw_text(args.text, args.source)
            result["w0"] = _ingested_to_dict(ingested)
            logger.info("[W0 INGESTION] → Oczyszczono %d znaków | Źródło: %s | Język: %s",
                        len(result["w0"].get("clean_content", "")),
                        result["w0"].get("source"), result["w0"].get("language"))
        except Exception as exc:
            logger.error("Błąd ingest text: %s", exc)
            result["error"] = str(exc)
    else:
        result["w0"] = {
            "source": args.source, "clean_content": args.text,
            "urgency_score": 0.0, "urgency_flag": False,
            "language": "pl", "word_count": len(args.text.split()),
            "note": "W0 niedostępny — fallback",
        }

    output = format_output(result, args.format, _table_ingestion)
    print(output)
    return 0


def _cmd_ingest_audio(args: argparse.Namespace) -> int:
    """Handler podkomendy 'ingest audio'."""
    db_dir = args.db_dir or DEFAULT_DB_DIR
    result: Dict[str, Any] = {"type": "audio", "input_length": len(args.transcript)}

    if DataIngestionEngine is not None:
        try:
            engine = DataIngestionEngine(db_path=db_dir)
            ingested = engine.normalize_audio_transcript(args.transcript)
            result["w0"] = _ingested_to_dict(ingested)
            logger.info("[W0 INGESTION] → Transkrypcja audio: %d znaków",
                        len(result["w0"].get("clean_content", "")))
        except Exception as exc:
            logger.error("Błąd ingest audio: %s", exc)
            result["error"] = str(exc)
    else:
        result["w0"] = {
            "source": "audio", "clean_content": args.transcript,
            "note": "W0 niedostępny — fallback",
        }

    output = format_output(result, args.format, _table_ingestion)
    print(output)
    return 0


def _cmd_ingest_markdown(args: argparse.Namespace) -> int:
    """Handler podkomendy 'ingest markdown'."""
    db_dir = args.db_dir or DEFAULT_DB_DIR
    result: Dict[str, Any] = {"type": "markdown", "input_length": len(args.content)}

    if DataIngestionEngine is not None:
        try:
            engine = DataIngestionEngine(db_path=db_dir)
            ingested = engine.normalize_markdown(args.content)
            result["w0"] = _ingested_to_dict(ingested)
            logger.info("[W0 INGESTION] → Markdown: %d znaków",
                        len(result["w0"].get("clean_content", "")))
        except Exception as exc:
            logger.error("Błąd ingest markdown: %s", exc)
            result["error"] = str(exc)
    else:
        result["w0"] = {
            "source": "markdown", "clean_content": args.content,
            "note": "W0 niedostępny — fallback",
        }

    output = format_output(result, args.format, _table_ingestion)
    print(output)
    return 0


def _cmd_ingest_webhook(args: argparse.Namespace) -> int:
    """Handler podkomendy 'ingest webhook'."""
    db_dir = args.db_dir or DEFAULT_DB_DIR
    result: Dict[str, Any] = {"type": "webhook", "source": args.source}

    try:
        payload = json.loads(args.payload)
    except json.JSONDecodeError:
        print(f"[BŁĄD] Nieprawidłowy JSON w payload: {args.payload}", file=sys.stderr)
        return 1

    result["payload_keys"] = list(payload.keys())

    if DataIngestionEngine is not None:
        try:
            engine = DataIngestionEngine(db_path=db_dir)
            ingested = engine.normalize_webhook(payload, args.source)
            result["w0"] = _ingested_to_dict(ingested)
            logger.info("[W0 INGESTION] → Webhook %s: %d znaków",
                        args.source, len(result["w0"].get("clean_content", "")))
        except Exception as exc:
            logger.error("Błąd ingest webhook: %s", exc)
            result["error"] = str(exc)
    else:
        result["w0"] = {
            "source": args.source, "clean_content": str(payload),
            "note": "W0 niedostępny — fallback",
        }

    output = format_output(result, args.format, _table_ingestion)
    print(output)
    return 0


# --- Handlery komend: identity ---


def _cmd_identity(args: argparse.Namespace) -> int:
    """Handler komendy 'identity' z podkomendami.

    Args:
        args: Sparsowane argumenty CLI.

    Returns:
        Kod wyjścia (0 = sukces, 1 = błąd).
    """
    subcmd = args.identity_cmd
    logger.info("Komenda identity: %s", subcmd)

    if subcmd is None:
        print("[BŁĄD] Brak podkomendy. Użyj: evaluate, dna, manifest, stats",
              file=sys.stderr)
        return 1

    try:
        if subcmd == "evaluate":
            return _cmd_identity_evaluate(args)
        elif subcmd == "dna":
            return _cmd_identity_dna(args)
        elif subcmd == "manifest":
            return _cmd_identity_manifest(args)
        elif subcmd == "stats":
            return _cmd_identity_stats(args)
        else:
            print(f"[BŁĄD] Nieznana podkomenda: {subcmd}", file=sys.stderr)
            return 1
    except Exception as exc:
        logger.error("Błąd komendy identity %s: %s", subcmd, exc)
        print(f"[BŁĄD] Nie udało się wykonać komendy identity {subcmd}: {exc}",
              file=sys.stderr)
        return 1


def _cmd_identity_evaluate(args: argparse.Namespace) -> int:
    """Handler podkomendy 'identity evaluate'."""
    db_dir = args.db_dir or DEFAULT_DB_DIR
    result: Dict[str, Any] = {"input_length": len(args.text)}

    if DataIngestionEngine is not None and IdentityCoreEngine is not None:
        try:
            w0_engine = DataIngestionEngine(db_path=db_dir)
            w1_engine = IdentityCoreEngine()
            ingested = w0_engine.normalize_raw_text(args.text)
            identity = w1_engine.evaluate_alignment(ingested)
            result.update(_identity_to_dict(identity))
            logger.info(
                "[W1 IDENTITY] → Alignment: %.2f | Klasyfikacja: %s | Route: %s",
                result.get("strategic_alignment_score", 0.0),
                result.get("classification", "?"),
                result.get("execution_route", "?"),
            )
        except Exception as exc:
            logger.error("Błąd identity evaluate: %s", exc)
            result["error"] = str(exc)
    else:
        result = {
            "strategic_alignment_score": 0.5,
            "classification": "routine",
            "execution_route": "delegate",
            "confidence": 0.5,
            "reasoning": "Moduł W1/W0 niedostępny — odpowiedź mockowana",
            "dna_match_details": {},
            "manifest_trace": [],
        }

    output = format_output(result, args.format, _table_identity)
    print(output)
    return 0


def _cmd_identity_dna(args: argparse.Namespace) -> int:
    """Handler podkomendy 'identity dna'."""
    result: Dict[str, Any] = {}

    if IdentityCoreEngine is not None:
        try:
            w1_engine = IdentityCoreEngine()
            result = w1_engine.get_dna_matrix()
            logger.info("[W1 IDENTITY] → DNA Matrix pobrana: %d elementów", len(result))
        except Exception as exc:
            logger.error("Błąd identity dna: %s", exc)
            result["error"] = str(exc)
    else:
        result = {
            "vision_clarity": 0.92,
            "execution_discipline": 0.88,
            "strategic_patience": 0.85,
            "creative_rigor": 0.78,
            "systematic_cruelty": 0.70,
            "meta_awareness": 0.90,
            "note": "Mock — W1 niedostępny",
        }

    output = format_output(result, args.format)
    print(output)
    return 0


def _cmd_identity_manifest(args: argparse.Namespace) -> int:
    """Handler podkomendy 'identity manifest'."""
    result: Dict[str, Any] = {}

    if IdentityCoreEngine is not None:
        try:
            w1_engine = IdentityCoreEngine()
            result = w1_engine.get_manifest()
            logger.info("[W1 IDENTITY] → Manifest pobrany: %d pryncypiów",
                        len(result.get("pryncypia", [])))
        except Exception as exc:
            logger.error("Błąd identity manifest: %s", exc)
            result["error"] = str(exc)
    else:
        result = {
            "name": "Karol-Core Manifest",
            "version": "2.0.0",
            "pryncypia": [
                "Każda decyzja musi mieć uzasadnienie strategiczne",
                "System przed komponentem — stabilność ponad wszystko",
                "Elegancja implementacji jest wymogiem, nie opcją",
            ],
            "note": "Mock — W1 niedostępny",
        }

    output = format_output(result, args.format)
    print(output)
    return 0


def _cmd_identity_stats(args: argparse.Namespace) -> int:
    """Handler podkomendy 'identity stats'."""
    result: Dict[str, Any] = {}

    if IdentityCoreEngine is not None:
        try:
            w1_engine = IdentityCoreEngine()
            result = w1_engine.get_stats()
            logger.info("[W1 IDENTITY] → Stats pobrane: %d ewaluacji",
                        result.get("total_evaluations", 0))
        except Exception as exc:
            logger.error("Błąd identity stats: %s", exc)
            result["error"] = str(exc)
    else:
        result = {
            "total_evaluations": 0,
            "classifications": {
                "core_project": 0, "experiment": 0, "research": 0,
                "routine": 0, "noise": 0,
            },
            "avg_confidence": 0.0,
            "note": "Mock — W1 niedostępny",
        }

    output = format_output(result, args.format)
    print(output)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Główna funkcja entry point CLI.

    Parsuje argumenty i kieruje do odpowiedniego handlera komendy.
    Obsługuje nadpisywanie formatu wyjścia z poziomu subkomendy
    (np. ``kk1.py system version --format table``).

    Args:
        argv: Opcjonalna lista argumentów (domyślnie sys.argv[1:]).

    Returns:
        Kod wyjścia procesu (0 = sukces, 1 = błąd).
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    # Tryb gadatliwy
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
        logger.debug("Tryb verbose włączony.")

    logger.debug("Sparsowane argumenty: %s", vars(args))

    # Brak komendy — wyświetl pomoc
    if args.command is None:
        parser.print_help()
        return 0

    # Scalanie formatu: subkomenda nadpisuje globalną opcję
    if getattr(args, "cmd_format", None) is not None:
        args.format = args.cmd_format
        logger.debug("Format nadpisany przez subkomendę: %s", args.format)

    # Dyspozytor komend
    command_handlers = {
        "process": _cmd_process,
        "dashboard": _cmd_dashboard,
        "agents": _cmd_agents,
        "memory": _cmd_memory,
        "improve": _cmd_improve,
        "system": _cmd_system,
        "config": _cmd_config,
        "protocol": _cmd_protocol,
        "ingest": _cmd_ingest,
        "identity": _cmd_identity,
    }

    handler = command_handlers.get(args.command)
    if handler is None:
        print(f"[BŁĄD] Nieznana komenda: {args.command}", file=sys.stderr)
        parser.print_help()
        return 1

    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
