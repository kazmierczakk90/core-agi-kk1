#!/usr/bin/env python3
"""
KK1 Core v2.0 — FUKO Parser (Factual Understanding & Knowledge Orchestration)
=============================================================================
Parser reguł decyzyjnych FUKO z Excela i integracja z silnikiem FUKAFlowV2.

Autor: KK1 Core Team
Wersja: 2.0.0

Funkcjonalności:
    - Wczytywanie reguł IF/THEN z arkusza 'Warunki_Logiczne' oraz 'Operacje'
    - Kompilacja warunków do wykonywalnych funkcji Pythona (bezpieczne eval)
    - Ewaluacja reguł przeciwko kontekstowi decyzyjnemu
    - Integracja z FUKAFlowV2 jako dodatkowa warstwa reguł (między intent
      parsing a style selection)
    - Persistencja reguł w SQLite (opcjonalna)
    - Eksport/import reguł (JSON)

Przykład użycia:
    >>> parser = FUKOParser()
    >>> rules = parser.load_rules()
    >>> matched = parser.evaluate({"urgency": 9.0, "intencja": "strategic"})
    >>> print(matched[0].action)
"""

from __future__ import annotations

import ast
import json
import operator
import os
import re
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# openpyxl jest opcjonalnym wymaganiem — parser działa też bez Excela
# (można ładować reguły z SQLite/JSON)
# ---------------------------------------------------------------------------
try:
    import openpyxl

    _HAS_OPENPYXL = True
except ImportError:  # pragma: no cover
    openpyxl = None  # type: ignore[assignment]
    _HAS_OPENPYXL = False


# =============================================================================
# MODELE DANYCH
# =============================================================================

@dataclass
class FUKORule:
    """Pojedyncza reguła decyzyjna FUKO.

    Atrybuty:
        id: Unikalny identyfikator reguły (generowany automatycznie).
        condition: Warunek IF w formacie czytelnym dla człowieka,
            np. ``"urgency > 8 AND intencja == 'strategic'"``.
        action: Akcja THEN, np. ``"route_to = '@ceo' AND priority = 'p0'"``.
        priority: Priorytet reguły: ``p0`` (najwyższy) … ``p3`` (najniższy).
        category: Kategoria reguły, np. ``"routing"``, ``"styling"``,
            ``"scoring"``, ``"protocol"``.
        description: Opis słowny reguły (dokumentacja / debugging).
        compiled_condition: Skompilowana funkcja ewaluacyjna lub ``None``
            jeśli warunek nie został jeszcze skompilowany.
        active: Czy reguła jest aktywna (można dezaktywować bez usuwania).
        source: Źródło reguły (np. ``"Warunki_Logiczne:R5"`` lub
            ``"Operacje:R8"``).
    """

    id: str
    condition: str
    action: str
    priority: str = "p2"
    category: str = "general"
    description: str = ""
    compiled_condition: Optional[Callable[[Dict[str, Any]], bool]] = None
    active: bool = True
    source: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serializuje regułę do słownika (``compiled_condition`` jest
        pomijane — nie da się serializować funkcji)."""
        return {
            "id": self.id,
            "condition": self.condition,
            "action": self.action,
            "priority": self.priority,
            "category": self.category,
            "description": self.description,
            "active": self.active,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FUKORule":
        """Tworzy instancję ``FUKORule`` ze słownika."""
        return cls(
            id=data.get("id", ""),
            condition=data.get("condition", ""),
            action=data.get("action", ""),
            priority=data.get("priority", "p2"),
            category=data.get("category", "general"),
            description=data.get("description", ""),
            compiled_condition=None,
            active=data.get("active", True),
            source=data.get("source", ""),
        )


# =============================================================================
# KOMPILATOR WARUNKÓW — bezpieczne parsowanie IF → funkcja Pythona
# =============================================================================

# Mapowanie operatorów używanych w warunkach Excel na operatory Pythona
_OPERATOR_MAP: Dict[str, str] = {
    "=": "==",
    "==": "==",
    "!=": "!=",
    "<>": "!=",
    ">": ">",
    "<": "<",
    ">=": ">=",
    "<=": "<=",
}

# Zbiór dozwolonych nazw w bezpiecznym eval — tylko operatory i typy podstawowe
_SAFE_EVAL_NAMES: Dict[str, Any] = {
    "True": True,
    "False": False,
    "None": None,
    "__builtins__": {},
}

# Dozwolone węzły AST — tylko wyrażenia logiczne i porównania
_ALLOWED_AST_NODES_BASE: List[type] = [
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.Constant,
    ast.Name,
    ast.Load,
    ast.Attribute,
    ast.Tuple,
    ast.List,
    ast.UnaryOp,
    ast.Not,
    ast.Call,
    ast.Subscript,
]

# ast.Str, ast.Num, ast.Index — przestarzałe od Python 3.8/3.9
# Dodajemy warunkowo dla starszych interpreterów
import warnings as _warnings_mod  # noqa: F811

for _ast_name in ("Str", "Num", "Index"):
    with _warnings_mod.catch_warnings():
        _warnings_mod.simplefilter("ignore", DeprecationWarning)
        _cls = getattr(ast, _ast_name, None)
    if _cls is not None:
        _ALLOWED_AST_NODES_BASE.append(_cls)

del _warnings_mod, _ast_name, _cls

_ALLOWED_AST_NODES: Tuple[type, ...] = tuple(_ALLOWED_AST_NODES_BASE)

# Regex do parsowania warunków w stylu Excel
_RE_CONDITION_SIMPLE = re.compile(
    r"^\s*\$?([a-zA-Z_][a-zA-Z0-9_]*)\s*"  # lewa strona (nazwa zmiennej, opcjonalnie z $)
    r"(==?|!=|<>|>=?|<=?)\s*"               # operator
    r"(.+)\s*$"                              # prawa strona (wartość)
)

_RE_BETWEEN = re.compile(
    r"^\s*\$?([a-zA-Z_][a-zA-Z0-9_]*)\s+BETWEEN\s+(.+?)\s+AND\s+(.+)\s*$",
    re.IGNORECASE,
)

_RE_IN = re.compile(
    r"^\s*\$?([a-zA-Z_][a-zA-Z0-9_]*)\s+IN\s*\(([^)]+)\)\s*$",
    re.IGNORECASE,
)

_RE_EXISTS = re.compile(
    r"^\s*(?:IF\s+)?\$?([a-zA-Z_][a-zA-Z0-9_]*)\s+EXISTS\s*$",
    re.IGNORECASE,
)


class ConditionCompiler:
    """Kompilator warunków IF z Excela do funkcji Pythona.

    Obsługiwane formaty warunków:
        - ``intencja = 'strategic'``  (proste przypisanie/porównanie)
        - ``urgency > 7``             (operator numeryczny)
        - ``confidence >= 0.8``       (liczby zmiennoprzecinkowe)
        - ``intencja = 'critical' AND urgency > 8``  (logiczne AND/OR)
        - ``style IN ('emergency', 'guardian')``     (membership check)
        - ``emotional_load BETWEEN 5 AND 9``         (range check)
        - ``$ENV = 'Biuro'``          (zmienne z prefiksem $)

    Wyjście: funkcja ``(context: dict) -> bool`` bezpieczna do wywołania.
    """

    @staticmethod
    def _sanitize_token(token: str) -> str:
        """Czyści token z białych znaków i opcjonalnego prefiksu $."""
        token = token.strip()
        if token.startswith("$"):
            token = token[1:]
        return token

    @staticmethod
    def _pythonize_value(value: str) -> str:
        """Konwertuje wartość z warunku Excel na poprawną składnię Pythona.

        - 'string' lub "string" → zostawia cudzysłowy
        - liczby → zostawia bez zmian
        - true/false/none → Pythonowy True/False/None
        - @referencja → '@referencja' (string)
        """
        value = value.strip()
        # String w cudzysłowie — zostaw
        if (value.startswith("'") and value.endswith("'")) or (
            value.startswith('"') and value.endswith('"')
        ):
            return value
        # Boolean / None
        lower = value.lower()
        if lower == "true":
            return "True"
        if lower == "false":
            return "False"
        if lower == "none":
            return "None"
        # Referencja @agent → string
        if value.startswith("@"):
            return repr(value)
        # Liczba
        try:
            float(value)
            return value
        except ValueError:
            pass
        # Domyślnie traktuj jako string
        return repr(value)

    @classmethod
    def compile_condition(
        cls, condition_raw: str
    ) -> Callable[[Dict[str, Any]], bool]:
        """Kompiluje warunek w formacie Excel do funkcji Pythona.

        Args:
            condition_raw: Surowy warunek z Excela.

        Returns:
            Funkcja ``(context: dict) -> bool``.

        Raises:
            ValueError: Gdy warunek jest pusty lub nieparsowalny.
        """
        if not condition_raw or not condition_raw.strip():
            return lambda _ctx: True  # brak warunku = zawsze pasuje

        condition = condition_raw.strip()
        py_expr = cls._parse_to_python(condition)

        # Bezpieczna walidacja AST
        try:
            tree = ast.parse(py_expr, mode="eval")
        except SyntaxError as exc:
            raise ValueError(f"Błąd składni w warunku: {condition!r} → {py_expr!r}") from exc

        for node in ast.walk(tree):
            if not isinstance(node, _ALLOWED_AST_NODES):
                raise ValueError(
                    f"Niedozwolony węzeł AST w warunku: {type(node).__name__} "
                    f"w wyrażeniu: {py_expr!r}"
                )

        # Kompilacja do kodu — bezpieczny eval z pustym __builtins__
        code = compile(tree, filename="<fuko_condition>", mode="eval")

        def evaluator(context: Dict[str, Any]) -> bool:
            """Ewaluuje warunek w kontekście podanym jako dict."""
            # Tworzymy przestrzeń nazw z kontekstu — tylko dozwolone zmienne
            namespace: Dict[str, Any] = dict(_SAFE_EVAL_NAMES)
            namespace.update(context)
            try:
                return bool(eval(code, namespace))
            except Exception:
                # W przypadku błędu (brak klucza w kontekście, zły typ) → False
                return False

        return evaluator

    @classmethod
    def _parse_to_python(cls, condition: str) -> str:
        """Parsuje warunek Excel na wyrażenie Pythona.

        Obsługuje:
            - proste porównania: ``a = 'b'`` → ``a == 'b'``
            - BETWEEN: ``a BETWEEN 5 AND 9`` → ``5 <= a <= 9``
            - IN: ``a IN ('x', 'y')`` → ``a in ('x', 'y')``
            - EXISTS: ``a EXISTS`` → ``a is not None``
            - AND/OR: rozdziela i łączy podwarunki
        """
        condition = condition.strip()

        # Usuń opcjonalne IF na początku
        if condition.upper().startswith("IF "):
            condition = condition[3:].strip()

        # Usuń opcjonalne THEN i wszystko po nim
        if " THEN " in condition.upper():
            idx = condition.upper().find(" THEN ")
            condition = condition[:idx].strip()

        # Najpierw obsłuż BETWEEN ... AND ... (zanim podzielimy po AND)
        condition = cls._preprocess_between(condition)

        # Rozdziel AND/OR — ale uwzględnij nawiasy
        return cls._parse_boolean_expr(condition)

    @classmethod
    def _preprocess_between(cls, expr: str) -> str:
        """Zamienia ``var BETWEEN low AND high`` na ``(low <= var <= high)``
        przed parsowaniem AND/OR, aby AND wewnątrz BETWEEN nie było
        mylone z operatorem logicznym."""
        pattern = re.compile(
            r'\$?([a-zA-Z_][a-zA-Z0-9_]*)\s+BETWEEN\s+(.+?)\s+AND\s+(.+?)(?=\s+(?:AND|OR)\s+|\s*$)',
            re.IGNORECASE,
        )

        def replace_between(m: Any) -> str:
            var = cls._sanitize_token(m.group(1))
            low = cls._pythonize_value(m.group(2))
            high = cls._pythonize_value(m.group(3))
            return f"({low} <= {var} <= {high})"

        return pattern.sub(replace_between, expr)

    @classmethod
    def _parse_boolean_expr(cls, expr: str) -> str:
        """Parsuje wyrażenie z AND/OR rekurencyjnie."""
        expr = expr.strip()

        # AND
        if " AND " in expr.upper():
            parts = cls._split_logical(expr, "AND")
            return " and ".join(cls._parse_atom(p) for p in parts)
        # OR
        if " OR " in expr.upper():
            parts = cls._split_logical(expr, "OR")
            return " or ".join(cls._parse_atom(p) for p in parts)

        return cls._parse_atom(expr)

    @staticmethod
    def _split_logical(expr: str, op: str) -> List[str]:
        """Dzieli wyrażenie na części po operatorze logicznym,
        uwzględniając nawiasy i cudzysłowy."""
        parts: List[str] = []
        current = ""
        depth = 0
        in_quote: Optional[str] = None
        i = 0
        expr_len = len(expr)
        op_upper = op.upper()
        op_len = len(op)

        while i < expr_len:
            ch = expr[i]

            # Obsługa cudzysłowów
            if ch in ('"', "'"):
                if in_quote is None:
                    in_quote = ch
                elif in_quote == ch:
                    in_quote = None
                current += ch
                i += 1
                continue

            if in_quote:
                current += ch
                i += 1
                continue

            # Nawiasy
            if ch == "(":
                depth += 1
                current += ch
                i += 1
                continue
            if ch == ")":
                depth -= 1
                current += ch
                i += 1
                continue

            # Sprawdź operator AND/OR
            if depth == 0 and expr.upper().startswith(op_upper, i):
                # Upewnij się że to jest pełny operator (spacja przed i po)
                before = i > 0 and expr[i - 1] in " \t"
                after = i + op_len < expr_len and expr[i + op_len] in " \t"
                if before and after:
                    if current.strip():
                        parts.append(current.strip())
                    current = ""
                    i += op_len
                    continue

            current += ch
            i += 1

        if current.strip():
            parts.append(current.strip())

        return parts

    @classmethod
    def _parse_atom(cls, atom: str) -> str:
        """Parsuje pojedynczy atom warunku (bez AND/OR)."""
        atom = atom.strip()

        # BETWEEN
        m = _RE_BETWEEN.match(atom)
        if m:
            var = cls._sanitize_token(m.group(1))
            low = cls._pythonize_value(m.group(2))
            high = cls._pythonize_value(m.group(3))
            return f"({low} <= {var} <= {high})"

        # IN
        m = _RE_IN.match(atom)
        if m:
            var = cls._sanitize_token(m.group(1))
            values_raw = m.group(2)
            # Parsuj wartości
            values = []
            for v in values_raw.split(","):
                values.append(cls._pythonize_value(v.strip()))
            return f"({var} in ({', '.join(values)}))"

        # EXISTS
        m = _RE_EXISTS.match(atom)
        if m:
            var = cls._sanitize_token(m.group(1))
            return f"({var} is not None and {var} != '')"

        # Proste porównanie
        m = _RE_CONDITION_SIMPLE.match(atom)
        if m:
            left = cls._sanitize_token(m.group(1))
            op_raw = m.group(2)
            right_raw = m.group(3).strip()

            # Obsługa operatorów
            py_op = _OPERATOR_MAP.get(op_raw, "==")

            # Specjalny przypadek: dla IN z pojedynczą wartością w cudzysłowie
            # np. ``intencja = 'strategic'`` — normalne porównanie
            py_value = cls._pythonize_value(right_raw)

            return f"({left} {py_op} {py_value})"

        # Fallback — zwróć atom tak jak jest (może być złożonym wyrażeniem)
        return atom


# =============================================================================
# PARSER FUKO — główna klasa
# =============================================================================

class FUKOParser:
    """Parser reguł decyzyjnych FUKO z Excela.

    Ładuje reguły z arkuszy ``Warunki_Logiczne`` oraz ``Operacje`` pliku
    ``KK1_OPERACJE_Skills.xlsx``, kompiluje je do funkcji ewaluacyjnych
    i udostępnia API do ewaluacji kontekstu decyzyjnego.

    Args:
        excel_path: Ścieżka do pliku Excel. Domyślnie:
            ``/mnt/agents/output/KK1_OPERACJE_Skills.xlsx``
        sqlite_path: Ścieżka do bazy SQLite dla persistencji.
            Jeśli ``None`` — persistencja wyłączona.

    Przykład:
        >>> parser = FUKOParser()
        >>> rules = parser.load_rules()          # wczytaj z Excela
        >>> matched = parser.evaluate({
        ...     "intencja": "strategic",
        ...     "urgency": 9.0,
        ...     "style": "guardian",
        ... })
        >>> for r in matched:
        ...     print(r.id, r.action)
    """

    # Domyślne ścieżki
    DEFAULT_EXCEL_PATH: str = "/mnt/agents/output/KK1_OPERACJE_Skills.xlsx"
    DEFAULT_SQLITE_PATH: Optional[str] = "/mnt/agents/output/kk1-core-v2/data/fuko_rules.db"

    # Mapowanie nazw arkuszy → priorytet źródła
    SHEET_PRIORITY: Dict[str, int] = {
        "Warunki_Logiczne": 0,  # najwyższy priorytet — główne reguły
        "Operacje": 1,          # reguły operacyjne
        "Maski": 2,             # maski behawioralne jako reguły
    }

    def __init__(
        self,
        excel_path: Optional[str] = None,
        sqlite_path: Optional[str] = None,
    ) -> None:
        self.excel_path: str = excel_path or self.DEFAULT_EXCEL_PATH
        self.sqlite_path: Optional[str] = sqlite_path or self.DEFAULT_SQLITE_PATH
        self._rules: List[FUKORule] = []
        self._rule_by_id: Dict[str, FUKORule] = {}
        self._compiler = ConditionCompiler()

        # Inicjalizacja SQLite jeśli włączona
        if self.sqlite_path:
            os.makedirs(os.path.dirname(self.sqlite_path), exist_ok=True)
            self._init_sqlite()

    # ------------------------------------------------------------------
    # Ładowanie reguł
    # ------------------------------------------------------------------

    def load_rules(self) -> List[FUKORule]:
        """Wczytuje reguły z Excela i zwraca listę ``FUKORule``.

        Kolejność źródeł:
            1. Arkusz ``Warunki_Logiczne`` — główne reguły IF/THEN.
            2. Arkusz ``Operacje`` — warunki z kolumny ``Warunek (P1)``.
            3. Arkusz ``Maski`` — wyzwalacze masek.

        Każda reguła jest automatycznie kompilowana do funkcji
        ewaluacyjnej.

        Returns:
            Lista wczytanych reguł.

        Raises:
            FileNotFoundError: Gdy plik Excel nie istnieje.
            RuntimeError: Gdy ``openpyxl`` nie jest zainstalowany.
        """
        if not _HAS_OPENPYXL:
            raise RuntimeError(
                "openpyxl jest wymagane do wczytywania reguł z Excela. "
                "Zainstaluj: pip install openpyxl"
            )

        if not os.path.exists(self.excel_path):
            raise FileNotFoundError(
                f"Plik Excel nie istnieje: {self.excel_path}"
            )

        wb = openpyxl.load_workbook(self.excel_path, data_only=True)

        all_rules: List[FUKORule] = []
        sheet_order = sorted(
            self.SHEET_PRIORITY.keys(),
            key=lambda s: self.SHEET_PRIORITY.get(s, 99),
        )

        for sheet_name in sheet_order:
            if sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                rules = self._parse_sheet(ws, sheet_name)
                all_rules.extend(rules)

        wb.close()

        self._rules = all_rules
        self._rebuild_index()

        # Zapisz do SQLite jeśli persistencja włączona
        if self.sqlite_path:
            self._persist_rules()

        return list(self._rules)

    def _parse_sheet(
        self, ws: Any, sheet_name: str
    ) -> List[FUKORule]:
        """Parsuje pojedynczy arkusz Excel i zwraca listę reguł."""
        rules: List[FUKORule] = []

        if sheet_name == "Warunki_Logiczne":
            rules = self._parse_warunki_logiczne(ws)
        elif sheet_name == "Operacje":
            rules = self._parse_operacje(ws)
        elif sheet_name == "Maski":
            rules = self._parse_maski(ws)

        return rules

    def _parse_warunki_logiczne(self, ws: Any) -> List[FUKORule]:
        """Parsuje arkusz 'Warunki_Logiczne'.

        Struktura (wiersz 4 = header, wiersze 5+ = dane):
            B (2): Warunek (Logic String) — np. ``IF $ENV=Biuro THEN {...}``
            C (3): Wyzwalacz — opis ludzki
            D (4): Protokół
            E (5): Akcja
            F (6): Priorytet (P0/P1/P2/P3)
            G (7): Opis Operacyjny
        """
        rules: List[FUKORule] = []
        row_idx = 0

        for row in ws.iter_rows(min_row=1, max_row=ws.max_row, values_only=True):
            row_idx += 1
            if row_idx < 5:  # pomijamy nagłówki
                continue

            # Kolumny: B=1, C=2, D=3, E=4, F=5, G=6 (0-indexed)
            raw_condition = (row[1] or "") if len(row) > 1 else ""
            trigger = (row[2] or "") if len(row) > 2 else ""
            protocol = (row[3] or "") if len(row) > 3 else ""
            action = (row[4] or "") if len(row) > 4 else ""
            priority = (row[5] or "p2") if len(row) > 5 else "p2"
            description = (row[6] or "") if len(row) > 6 else ""

            # Pomiń puste wiersze
            if not raw_condition and not action:
                continue

            # Parsuj warunek i akcję z formatu IF ... THEN {...}
            condition, parsed_action = self._extract_condition_action(
                str(raw_condition)
            )
            # Jeśli akcja nie została wyekstrahowana z warunku, użyj kolumny Akcja
            if not parsed_action and action:
                parsed_action = str(action)

            # Kategoria na podstawie protokołu lub treści
            category = self._infer_category(condition, parsed_action, str(protocol))

            rule_id = f"fuko_wl_{row_idx}"

            try:
                compiled = self._compiler.compile_condition(condition)
            except ValueError as exc:
                # W przypadku błędu kompilacji — reguła bez kompilacji (fallback)
                compiled = None

            rule = FUKORule(
                id=rule_id,
                condition=condition,
                action=parsed_action,
                priority=str(priority).lower().strip() or "p2",
                category=category,
                description=str(description) or str(trigger),
                compiled_condition=compiled,
                active=True,
                source=f"Warunki_Logiczne:R{row_idx}",
            )
            rules.append(rule)

        return rules

    def _parse_operacje(self, ws: Any) -> List[FUKORule]:
        """Parsuje arkusz 'Operacje'.

        Struktura (wiersz 4 = header, wiersze 5+ = dane):
            B (1): Lp
            C (2): Waga (P0/P1/P2/P3)
            D (3): Czasownik
            E (4): Rzeczownik
            F (5): Atrybuty
            G (6): Miejsce
            H (7): Warunek (P1) — IF/THEN
            I (8): Sytuacja
            J (9): Maska
            K (10): Wyzwalacz
            L (11): Narzędzie / Efekt
            M (12): Uzasadnienie
            N (13): Status / Log
        """
        rules: List[FUKORule] = []
        row_idx = 0

        for row in ws.iter_rows(min_row=1, max_row=ws.max_row, values_only=True):
            row_idx += 1
            if row_idx < 5:
                continue

            # Warunek jest w kolumnie H (index 7)
            raw_condition = (row[7] or "") if len(row) > 7 else ""
            if not raw_condition:
                continue  # pomiń operacje bez warunków

            # Waga (priorytet) — kolumna C (index 2)
            priority = (row[2] or "p2") if len(row) > 2 else "p2"
            # Czasownik + Rzeczownik — kolumny D, E
            czasownik = (row[3] or "") if len(row) > 3 else ""
            rzeczownik = (row[4] or "") if len(row) > 4 else ""
            # Maska — kolumna J (index 9)
            maska = (row[9] or "") if len(row) > 9 else ""
            # Sytuacja — kolumna I (index 8)
            sytuacja = (row[8] or "") if len(row) > 8 else ""
            # Uzasadnienie — kolumna M (index 12)
            uzasadnienie = (row[12] or "") if len(row) > 12 else ""

            condition, action = self._extract_condition_action(str(raw_condition))

            # Kategoria na podstawie maski
            category = "routing" if maska else "general"
            if maska:
                category = str(maska).lower().replace(" ", "_")

            rule_id = f"fuko_op_{row_idx}"

            try:
                compiled = self._compiler.compile_condition(condition)
            except ValueError:
                compiled = None

            description = f"Operacja: {czasownik} {rzeczownik}"
            if sytuacja:
                description += f" | Sytuacja: {sytuacja}"

            rule = FUKORule(
                id=rule_id,
                condition=condition,
                action=action,
                priority=str(priority).lower().strip() or "p2",
                category=category,
                description=description,
                compiled_condition=compiled,
                active=True,
                source=f"Operacje:R{row_idx}",
            )
            rules.append(rule)

        return rules

    def _parse_maski(self, ws: Any) -> List[FUKORule]:
        """Parsuje arkusz 'Maski' jako reguły wyzwalające.

        Struktura (wiersz 4 = header):
            B (1): Maska
            C (2): Typ
            D (3): Cecha
            E (4): Wyzwalacz — IF/THEN
            F (5): Protokół
            G (6): Efekt
            H (7): Rola w Systemie
        """
        rules: List[FUKORule] = []
        row_idx = 0

        for row in ws.iter_rows(min_row=1, max_row=ws.max_row, values_only=True):
            row_idx += 1
            if row_idx < 5:
                continue

            # Wyzwalacz — kolumna E (index 4)
            raw_trigger = (row[4] or "") if len(row) > 4 else ""
            if not raw_trigger:
                continue

            # Maska — kolumna B (index 1)
            maska = (row[1] or "") if len(row) > 1 else ""
            # Typ — kolumna C (index 2)
            typ = (row[2] or "") if len(row) > 2 else ""
            # Protokół — kolumna F (index 5)
            protocol = (row[5] or "") if len(row) > 5 else ""
            # Efekt — kolumna G (index 6)
            efekt = (row[6] or "") if len(row) > 6 else ""
            # Rola — kolumna H (index 7)
            rola = (row[7] or "") if len(row) > 7 else ""

            condition, action = self._extract_condition_action(str(raw_trigger))

            rule_id = f"fuko_mk_{row_idx}"

            try:
                compiled = self._compiler.compile_condition(condition)
            except ValueError:
                compiled = None

            rule = FUKORule(
                id=rule_id,
                condition=condition,
                action=action or str(protocol),
                priority="p1",
                category=f"mask_{str(maska).lower().replace(' ', '_')}" if maska else "styling",
                description=f"Maska {maska} ({typ}): {efekt}",
                compiled_condition=compiled,
                active=True,
                source=f"Maski:R{row_idx}",
            )
            rules.append(rule)

        return rules

    @staticmethod
    def _extract_condition_action(raw: str) -> Tuple[str, str]:
        """Ekstrahuje warunek IF i akcję THEN z surowego stringa.

        Formaty wejściowe:
            - ``IF $ENV=Biuro THEN {MODE: Muse; SET variants: 5}``
            - ``IF $URGENCY > 8 THEN {MODE: Sprint Master; ...}``
            - ``SET $VALIDATION_LEVEL = 1; SCAN FOR DRIFT > 0.78`` (bez IF)
            - ``PRIORITY: EAN > BRAND+MODEL; REJECT USED/REFURBISHED``

        Returns:
            (condition, action) — oba mogą być puste.
        """
        raw = raw.strip()
        if not raw:
            return "", ""

        # Format: IF ... THEN ...
        upper = raw.upper()
        if upper.startswith("IF ") and " THEN " in upper:
            then_idx = upper.find(" THEN ")
            condition = raw[3:then_idx].strip()
            action = raw[then_idx + 6:].strip()
            # Usuń nawiasy klamrowe z akcji
            action = action.strip("{} ").strip()
            return condition, action

        # Format: SET ... (bez IF — zawsze aktywne)
        if upper.startswith("SET "):
            return "", raw

        # Format: PRIORITY: ... (bez IF)
        if upper.startswith("PRIORITY:"):
            return "", raw

        # Format: COMPARE ... (bez IF)
        if upper.startswith("COMPARE "):
            return "", raw

        # Domyślnie traktuj jako warunek bez akcji
        return raw, ""

    @staticmethod
    def _infer_category(condition: str, action: str, protocol: str) -> str:
        """Dedukuje kategorię reguły na podstawie treści."""
        txt = f"{condition} {action} {protocol}".lower()

        if "route" in txt or "mode" in txt or "agent" in txt or "@" in txt:
            return "routing"
        if "style" in txt or "mode" in txt or "muse" in txt or "guardian" in txt:
            return "styling"
        if "priority" in txt or "score" in txt or "urgency" in txt:
            return "scoring"
        if "protocol" in txt or "fuko" in txt:
            return "protocol"
        if "check" in txt or "valid" in txt or "audit" in txt or "drift" in txt:
            return "validation"
        if "emergency" in txt or "kryzys" in txt or "awaria" in txt:
            return "emergency"

        return "general"

    # ------------------------------------------------------------------
    # Ewaluacja
    # ------------------------------------------------------------------

    def evaluate(self, context: Dict[str, Any]) -> List[FUKORule]:
        """Ewaluuje wszystkie aktywne reguły przeciwko kontekstowi.

        Kontekst powinien zawierać klucze używane w warunkach reguł,
        np. ``{"intencja": "strategic", "urgency": 8.5, "style": "guardian"}``.

        Reguły są zwracane posortowane: najpierw reguły **z warunkiem**
        (wg priorytetu p0 → p3, potem kolejności wczytania), a na końcu
        reguły bezwarunkowe (pusty ``condition``).

        Args:
            context: Słownik z wartościami do ewaluacji.

        Returns:
            Lista dopasowanych reguł (tylko aktywne, spełniające warunek).
        """
        matched: List[Tuple[int, int, int, FUKORule]] = []

        for idx, rule in enumerate(self._rules):
            if not rule.active:
                continue
            if self.evaluate_single(rule, context):
                priority_order = self._priority_order(rule.priority)
                # Reguły bez warunku (pusty condition) idą na koniec — sort=1
                has_condition = 0 if rule.condition else 1
                matched.append((has_condition, priority_order, idx, rule))

        # Sortuj: najpierw reguły z warunkiem, potem priorytet, potem kolejność
        matched.sort(key=lambda x: (x[0], x[1], x[2]))
        return [r for _, _, _, r in matched]

    def evaluate_single(self, rule: FUKORule, context: Dict[str, Any]) -> bool:
        """Ewaluuje pojedynczą regułę przeciwko kontekstowi.

        Użyje ``compiled_condition`` jeśli dostępne, w przeciwnym razie
        kompiluje warunek na bieżąco (fallback).

        Args:
            rule: Reguła do ewaluacji.
            context: Kontekst decyzyjny.

        Returns:
            ``True`` jeśli warunek reguły jest spełniony.
        """
        # Brak warunku = zawsze pasuje
        if not rule.condition:
            return True

        func = rule.compiled_condition
        if func is None:
            try:
                func = self._compiler.compile_condition(rule.condition)
            except ValueError:
                return False

        try:
            return func(context)
        except Exception:
            return False

    @staticmethod
    def _priority_order(priority: str) -> int:
        """Zwraca numeryczną wartość priorytetu (0=p0, 3=p3)."""
        mapping = {"p0": 0, "p1": 1, "p2": 2, "p3": 3}
        return mapping.get(priority.lower(), 2)

    # ------------------------------------------------------------------
    # Zarządzanie regułami (CRUD)
    # ------------------------------------------------------------------

    def get_rules_by_category(self, category: str) -> List[FUKORule]:
        """Zwraca reguły z danej kategorii (tylko aktywne)."""
        return [
            r for r in self._rules
            if r.active and r.category.lower() == category.lower()
        ]

    def get_rules_by_priority(self, priority: str) -> List[FUKORule]:
        """Zwraca reguły z danego priorytetu (tylko aktywne)."""
        return [
            r for r in self._rules
            if r.active and r.priority.lower() == priority.lower()
        ]

    def add_rule(self, rule: FUKORule) -> None:
        """Dodaje nową regułę dynamicznie.

        Jeśli reguła z tym samym ``id`` już istnieje — zostanie zastąpiona.
        """
        # Kompiluj warunek jeśli nie został skompilowany
        if rule.compiled_condition is None and rule.condition:
            try:
                rule.compiled_condition = self._compiler.compile_condition(
                    rule.condition
                )
            except ValueError:
                pass  # zostaje None

        # Usuń starą regułę o tym samym ID
        self._rules = [r for r in self._rules if r.id != rule.id]
        self._rules.append(rule)
        self._rule_by_id[rule.id] = rule

        if self.sqlite_path:
            self._persist_rules()

    def deactivate_rule(self, rule_id: str) -> bool:
        """Dezaktywuje regułę o podanym ID.

        Returns:
            ``True`` jeśli reguła została znaleziona i dezaktywowana.
        """
        rule = self._rule_by_id.get(rule_id)
        if rule:
            rule.active = False
            if self.sqlite_path:
                self._persist_rules()
            return True
        return False

    def activate_rule(self, rule_id: str) -> bool:
        """Aktywuje wcześniej dezaktywowaną regułę.

        Returns:
            ``True`` jeśli reguła została znaleziona i aktywowana.
        """
        rule = self._rule_by_id.get(rule_id)
        if rule:
            rule.active = True
            if self.sqlite_path:
                self._persist_rules()
            return True
        return False

    def remove_rule(self, rule_id: str) -> bool:
        """Usuwa regułę całkowicie.

        Returns:
            ``True`` jeśli reguła została znaleziona i usunięta.
        """
        if rule_id in self._rule_by_id:
            self._rules = [r for r in self._rules if r.id != rule_id]
            del self._rule_by_id[rule_id]
            if self.sqlite_path:
                self._persist_rules()
            return True
        return False

    def get_rule(self, rule_id: str) -> Optional[FUKORule]:
        """Zwraca pojedynczą regułę po ID lub ``None``."""
        return self._rule_by_id.get(rule_id)

    # ------------------------------------------------------------------
    # Eksport / import
    # ------------------------------------------------------------------

    def export_rules(self) -> List[Dict[str, Any]]:
        """Eksportuje wszystkie reguły jako listę słowników (dla API/JSON)."""
        return [r.to_dict() for r in self._rules]

    def export_to_json(self, filepath: str) -> None:
        """Zapisuje wszystkie reguły do pliku JSON."""
        with open(filepath, "w", encoding="utf-8") as fh:
            json.dump(self.export_rules(), fh, ensure_ascii=False, indent=2)

    def import_from_json(self, filepath: str) -> int:
        """Wczytuje reguły z pliku JSON.

        Returns:
            Liczba wczytanych reguł.
        """
        with open(filepath, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        count = 0
        for item in data:
            rule = FUKORule.from_dict(item)
            self.add_rule(rule)
            count += 1

        return count

    # ------------------------------------------------------------------
    # Statystyki
    # ------------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        """Zwraca statystyki parsera.

        Returns:
            Słownik z kluczami: ``total``, ``active``, ``inactive``,
            ``by_category``, ``by_priority``, ``by_source``.
        """
        total = len(self._rules)
        active = sum(1 for r in self._rules if r.active)
        inactive = total - active

        by_category: Dict[str, int] = {}
        by_priority: Dict[str, int] = {}
        by_source: Dict[str, int] = {}
        compiled_ok = sum(
            1 for r in self._rules if r.compiled_condition is not None
        )

        for r in self._rules:
            by_category[r.category] = by_category.get(r.category, 0) + 1
            by_priority[r.priority] = by_priority.get(r.priority, 0) + 1
            src = r.source.split(":")[0] if r.source else "unknown"
            by_source[src] = by_source.get(src, 0) + 1

        return {
            "total": total,
            "active": active,
            "inactive": inactive,
            "by_category": by_category,
            "by_priority": by_priority,
            "by_source": by_source,
            "compiled_ok": compiled_ok,
            "compiled_failed": total - compiled_ok,
        }

    # ------------------------------------------------------------------
    # Metody prywatne — indeksowanie i SQLite
    # ------------------------------------------------------------------

    def _rebuild_index(self) -> None:
        """Przebudowuje indeks ``rule_by_id``."""
        self._rule_by_id = {r.id: r for r in self._rules}

    def _init_sqlite(self) -> None:
        """Inicjalizuje schemat bazy SQLite."""
        conn = sqlite3.connect(self.sqlite_path)
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS fuko_rules (
                id TEXT PRIMARY KEY,
                condition TEXT NOT NULL,
                action TEXT NOT NULL,
                priority TEXT DEFAULT 'p2',
                category TEXT DEFAULT 'general',
                description TEXT DEFAULT '',
                active INTEGER DEFAULT 1,
                source TEXT DEFAULT '',
                updated_at REAL DEFAULT 0
            )
            """
        )
        conn.commit()
        conn.close()

    def _persist_rules(self) -> None:
        """Zapisuje bieżące reguły do bazy SQLite (REPLACE)."""
        conn = sqlite3.connect(self.sqlite_path)
        cur = conn.cursor()
        cur.execute("DELETE FROM fuko_rules")
        now = time.time()
        for r in self._rules:
            cur.execute(
                """
                INSERT INTO fuko_rules
                (id, condition, action, priority, category, description,
                 active, source, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r.id,
                    r.condition,
                    r.action,
                    r.priority,
                    r.category,
                    r.description,
                    1 if r.active else 0,
                    r.source,
                    now,
                ),
            )
        conn.commit()
        conn.close()

    def load_from_sqlite(self) -> List[FUKORule]:
        """Wczytuje reguły z lokalnej bazy SQLite (zamiast Excela).

        Returns:
            Lista wczytanych reguł.
        """
        if not self.sqlite_path or not os.path.exists(self.sqlite_path):
            return []

        conn = sqlite3.connect(self.sqlite_path)
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, condition, action, priority, category,
                   description, active, source
            FROM fuko_rules
            ORDER BY updated_at DESC
            """
        )

        rules: List[FUKORule] = []
        for row in cur.fetchall():
            rule = FUKORule(
                id=row[0],
                condition=row[1],
                action=row[2],
                priority=row[3],
                category=row[4],
                description=row[5],
                compiled_condition=None,
                active=bool(row[6]),
                source=row[7],
            )
            # Próba rekompilacji
            if rule.condition:
                try:
                    rule.compiled_condition = (
                        self._compiler.compile_condition(rule.condition)
                    )
                except ValueError:
                    pass
            rules.append(rule)

        conn.close()
        self._rules = rules
        self._rebuild_index()
        return rules


# =============================================================================
# APLIKATOR AKCJI — parsuje i aplikuje akcje THEN na decyzji
# =============================================================================

def _apply_action(decision: Dict[str, Any], action: str) -> None:
    """Parsuje i aplikuje akcję THEN na strukturze decyzji.

    Obsługiwane formaty akcji:
        - ``route_to = '@ceo'`` → modyfikuje ``routing.target_agent``
        - ``priority = 'p0'`` → modyfikuje ``priority``
        - ``style = 'emergency'`` → modyfikuje ``style.mode``
        - ``MODE: Muse`` → alias dla ``style.mode``
        - ``PROTOCOL: FUKO-LITE`` → dodaje do ``metadata.protocol``
        - ``IGNORE: P3-Attributes`` → ``style.p3_enabled = False``
        - ``FOCUS: P0, P1`` → dodaje ``metadata.focus``
        - ``SET variants: 5`` → dodaje do ``metadata.variants``

    Args:
        decision: Słownik decyzji (modyfikowany in-place).
        action: Surowy string akcji z reguły.
    """
    if not action:
        return

    # Podziel na poszczególne instrukcje (rozdzielone średnikiem)
    instructions = [inst.strip() for inst in action.split(";") if inst.strip()]

    for inst in instructions:
        _apply_single_instruction(decision, inst)


def _apply_single_instruction(decision: Dict[str, Any], inst: str) -> None:
    """Aplikuje pojedynczą instrukcję akcji."""
    inst = inst.strip()
    if not inst:
        return

    # Normalizuj: usuń nawiasy klamrowe
    inst = inst.strip("{} ").strip()

    # Format: KEY = VALUE lub KEY: VALUE
    if "=" in inst:
        parts = inst.split("=", 1)
        key = parts[0].strip()
        value = parts[1].strip().strip("'\"\"'")
    elif ":" in inst:
        parts = inst.split(":", 1)
        key = parts[0].strip()
        value = parts[1].strip().strip("'\"\"'")
    else:
        # Nie rozpoznano formatu — dodaj do metadata
        key = inst
        value = True

    key_lower = key.lower()

    # --- Routing ---
    if key_lower in ("route_to", "route", "target_agent"):
        decision.setdefault("routing", {})
        decision["routing"]["target_agent"] = value
        if "modified_fields" not in decision:
            decision["modified_fields"] = []
        decision["modified_fields"].append("routing.target_agent")
        return

    # --- Priorytet ---
    if key_lower in ("priority", "prio"):
        decision["priority"] = value
        decision.setdefault("modified_fields", []).append("priority")
        return

    # --- Styl ---
    if key_lower in ("style", "mode"):
        decision.setdefault("style", {})
        decision["style"]["mode"] = value
        decision.setdefault("modified_fields", []).append("style.mode")
        return

    # --- P3 enable/disable ---
    if key_lower in ("ignore",) and "p3" in str(value).lower():
        decision.setdefault("style", {})
        decision["style"]["p3_enabled"] = False
        decision.setdefault("modified_fields", []).append("style.p3_enabled")
        return

    # --- Focus ---
    if key_lower in ("focus",):
        decision.setdefault("metadata", {})
        focus_items = [v.strip() for v in str(value).split(",")]
        decision["metadata"]["focus"] = focus_items
        decision.setdefault("modified_fields", []).append("metadata.focus")
        return

    # --- Protocol ---
    if key_lower in ("protocol",):
        decision.setdefault("metadata", {})
        decision["metadata"]["protocol"] = value
        decision.setdefault("modified_fields", []).append("metadata.protocol")
        return

    # --- SET / variants ---
    if key_lower.startswith("set "):
        inner_key = key[4:].strip()
        decision.setdefault("metadata", {})
        # Próba konwersji na int/float
        decision["metadata"][inner_key] = _coerce_value(value)
        decision.setdefault("modified_fields", []).append(f"metadata.{inner_key}")
        return

    if key_lower in ("variants",):
        decision.setdefault("metadata", {})
        decision["metadata"]["variants"] = _coerce_value(value)
        decision.setdefault("modified_fields", []).append("metadata.variants")
        return

    if key_lower in ("check",):
        decision.setdefault("metadata", {})
        decision["metadata"]["check"] = value
        decision.setdefault("modified_fields", []).append("metadata.check")
        return

    if key_lower in ("set_auto", "auto"):
        decision.setdefault("metadata", {})
        decision["metadata"]["auto"] = True
        decision.setdefault("modified_fields", []).append("metadata.auto")
        return

    # Fallback — dodaj do metadata
    decision.setdefault("metadata", {})
    decision["metadata"][key] = _coerce_value(value)


def _coerce_value(value: Any) -> Any:
    """Próbuje skonwertować wartość na int/float/bool, w przeciwnym razie
    zostawia jako string."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if not isinstance(value, str):
        return value

    s = value.strip()

    # Boolean
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False

    # Int
    try:
        return int(s)
    except ValueError:
        pass

    # Float
    try:
        return float(s)
    except ValueError:
        pass

    return s


# =============================================================================
# INTEGRACJA Z FUKAFLOWV2
# =============================================================================

def patch_fuko_engine(
    fuko_engine: "FUKAFlowV2", parser: FUKOParser
) -> "FUKAFlowV2":
    """Łata silnik FUKAFlowV2 o warstwę reguł FUKO z Excela.

    Reguły są sprawdzane **po** intent parsing, **przed** style selection.
    Jeśli reguła FUKO pasuje do kontekstu — modyfikuje decyzję zgodnie
    z akcją THEN (np. zmienia routing, priorytet, styl, protokół).

    Args:
        fuko_engine: Instancja ``FUKAFlowV2`` do załatania.
        parser: Skonfigurowany ``FUKOParser`` z załadowanymi regułami.

    Returns:
        Załatany silnik (ten sam obiekt, modyfikowany in-place).
    """
    # Zachowaj oryginalną metodę process
    original_process = fuko_engine.process

    def enhanced_process(user_input: str) -> Dict[str, Any]:
        """Rozszerzony pipeline: Intent → FUKO Rules → Style → ..."""
        # Krok 1: Wywołaj oryginalny process
        decision = original_process(user_input)

        # Jeśli decyzja została odrzucona — nie przetwarzaj dalej
        if decision.get("status") == "REJECTED":
            decision["fuko_rules"] = {
                "matched_count": 0,
                "modified": False,
                "note": "Decyzja odrzucona przed ewaluacją FUKO",
            }
            return decision

        # Krok 2: Przygotuj kontekst dla parsera FUKO
        context = _build_fuko_context(decision, user_input)

        # Krok 3: Ewaluuj reguły FUKO
        matched = parser.evaluate(context)

        # Krok 4: Jeśli jakaś reguła pasuje — zmodyfikuj decyzję
        if matched:
            top_rule = matched[0]  # najwyższy priorytet
            decision["fuko_rules"] = {
                "matched_count": len(matched),
                "top_rule": {
                    "id": top_rule.id,
                    "condition": top_rule.condition,
                    "action": top_rule.action,
                    "priority": top_rule.priority,
                    "category": top_rule.category,
                },
                "modified": False,
                "all_matches": [
                    {"id": r.id, "priority": r.priority, "category": r.category}
                    for r in matched
                ],
            }
            # Parsuj akcję i aplikuj
            _apply_action(decision, top_rule.action)
            if decision.get("modified_fields"):
                decision["fuko_rules"]["modified"] = True
                decision["fuko_rules"]["modified_fields"] = decision[
                    "modified_fields"
                ]
        else:
            decision["fuko_rules"] = {
                "matched_count": 0,
                "modified": False,
            }

        return decision

    fuko_engine.process = enhanced_process  # type: ignore[method-assign]
    return fuko_engine


def _build_fuko_context(
    decision: Dict[str, Any], user_input: str
) -> Dict[str, Any]:
    """Buduje kontekst FUKO z decyzji FUKAFlowV2.

    Mapuje strukturę decyzji FUKAFlowV2 na klucze oczekiwane przez
    reguły FUKO (zgodne z nazwami w Excelu).
    """
    intent_data = decision.get("intent", {})
    scoring_data = decision.get("scoring", {})
    style_data = decision.get("style", {})
    routing_data = decision.get("routing", {})

    ctx: Dict[str, Any] = {
        # Intencja (małe litery)
        "intencja": intent_data.get("type", "unknown"),
        "intent": intent_data.get("type", "unknown"),
        "confidence": intent_data.get("confidence", 0.0),
        # Scoring (małe litery)
        "urgency": scoring_data.get("urgency", 0.0),
        "urgency_score": scoring_data.get("urgency", 0.0),
        "complexity": scoring_data.get("complexity", 0.0),
        "complexity_score": scoring_data.get("complexity", 0.0),
        "emotional_load": scoring_data.get("emotional_load", 0.0),
        # Styl (małe litery)
        "style": style_data.get("mode", "guardian"),
        "style_mode": style_data.get("mode", "guardian"),
        "p3_enabled": style_data.get("p3_enabled", True),
        # Routing
        "target_agent": routing_data.get("target_agent", "@system"),
        # Priorytet
        "priority": decision.get("priority", "p2"),
        # Surowe wejście
        "input": user_input,
        # Środowisko (małe litery)
        "env": "Biuro",
    }

    # Reguły z Excela często używają DUŻYCH LITER ($URGENCY, $ENV)
    # — dodajemy duplikaty z wielkimi literami dla kompatybilności.
    ctx["ENV"] = ctx["env"]
    ctx["URGENCY"] = ctx["urgency"]
    ctx["URGENCY_SCORE"] = ctx["urgency_score"]
    ctx["COMPLEXITY"] = ctx["complexity"]
    ctx["COMPLEXITY_SCORE"] = ctx["complexity_score"]
    ctx["EMOTIONAL_LOAD"] = ctx["emotional_load"]
    ctx["INTENCJA"] = ctx["intencja"]
    ctx["INTENT"] = ctx["intent"]
    ctx["CONFIDENCE"] = ctx["confidence"]
    ctx["STYLE"] = ctx["style"]
    ctx["STYLE_MODE"] = ctx["style_mode"]
    ctx["P3_ENABLED"] = ctx["p3_enabled"]
    ctx["TARGET_AGENT"] = ctx["target_agent"]
    ctx["PRIORITY"] = ctx["priority"]
    ctx["INPUT"] = ctx["input"]

    return ctx


# =============================================================================
# FUNKCJE POMOCNICZE / UTILS
# =============================================================================

def create_default_parser(
    excel_path: Optional[str] = None,
) -> FUKOParser:
    """Tworzy parser z domyślną konfiguracją i od razu ładuje reguły.

    Args:
        excel_path: Opcjonalna ścieżka do Excela (domyślnie standardowa).

    Returns:
        Skonfigurowany i gotowy do użycia ``FUKOParser``.
    """
    parser = FUKOParser(excel_path=excel_path)
    try:
        parser.load_rules()
    except (FileNotFoundError, RuntimeError):
        # Fallback — spróbuj SQLite
        if parser.sqlite_path and os.path.exists(parser.sqlite_path):
            parser.load_from_sqlite()
    return parser


def print_rule_table(rules: List[FUKORule]) -> None:
    """Drukuje reguły w formie tabeli (pomocne przy debugowaniu)."""
    header = f"{'ID':<20} {'PRI':<4} {'CAT':<15} {'ACTIVE':<7} {'CONDITION':<40} {'ACTION':<30}"
    print(header)
    print("-" * len(header))
    for r in rules:
        cond = r.condition[:38] + ".." if len(r.condition) > 40 else r.condition
        act = r.action[:28] + ".." if len(r.action) > 30 else r.action
        print(
            f"{r.id:<20} {r.priority:<4} {r.category:<15} "
            f"{'TAK' if r.active else 'NIE':<7} {cond:<40} {act:<30}"
        )


# =============================================================================
# SELF-TEST — uruchom ``python fuko_parser.py`` dla szybkiej weryfikacji
# =============================================================================

if __name__ == "__main__":
    print("=" * 70)
    print("FUKO Parser v2.0 — Self-Test")
    print("=" * 70)

    # Test 1: Kompilator warunków
    print("\n[TEST 1] Kompilator warunków")
    compiler = ConditionCompiler()

    test_cases = [
        ("urgency > 8", {"urgency": 9.0}, True),
        ("urgency > 8", {"urgency": 5.0}, False),
        ("intencja = 'strategic'", {"intencja": "strategic"}, True),
        ("intencja = 'strategic'", {"intencja": "operational"}, False),
        ("urgency > 7 AND intencja = 'strategic'", {"urgency": 8.5, "intencja": "strategic"}, True),
        ("urgency > 7 AND intencja = 'strategic'", {"urgency": 8.5, "intencja": "operational"}, False),
        ("style IN ('emergency', 'guardian')", {"style": "guardian"}, True),
        ("style IN ('emergency', 'guardian')", {"style": "muse"}, False),
        ("emotional_load BETWEEN 5 AND 9", {"emotional_load": 7.0}, True),
        ("emotional_load BETWEEN 5 AND 9", {"emotional_load": 3.0}, False),
        ("confidence >= 0.8", {"confidence": 0.85}, True),
        ("confidence >= 0.8", {"confidence": 0.5}, False),
        ("$ENV = 'Biuro'", {"ENV": "Biuro"}, True),
        ("", {}, True),  # pusty warunek = zawsze True
    ]

    passed = 0
    for cond, ctx, expected in test_cases:
        func = compiler.compile_condition(cond)
        result = func(ctx)
        status = "OK" if result == expected else "FAIL"
        if result == expected:
            passed += 1
        print(f"  [{status}] {cond!r:45} → {result} (expected {expected})")

    print(f"\n  Wynik: {passed}/{len(test_cases)} testów zdanych")

    # Test 2: Parser z Excela
    print("\n[TEST 2] Ładowanie reguł z Excela")
    try:
        parser = FUKOParser()
        rules = parser.load_rules()
        print(f"  Załadowano {len(rules)} reguł")

        stats = parser.get_stats()
        print(f"  Statystyki: {stats}")

        # Ewaluacja przykładowego kontekstu
        ctx = {
            "intencja": "strategic",
            "urgency": 9.0,
            "style": "guardian",
            "ENV": "Biuro",
            "confidence": 0.85,
        }
        matched = parser.evaluate(ctx)
        print(f"  Dopasowane reguły dla kontekstu {ctx}:")
        for r in matched[:5]:
            print(f"    - {r.id} ({r.priority}): {r.condition} → {r.action}")

    except FileNotFoundError:
        print("  [SKIP] Plik Excel nie istnieje — pominięto test")
    except RuntimeError as e:
        print(f"  [SKIP] {e}")

    # Test 3: Aplikator akcji
    print("\n[TEST 3] Aplikator akcji")
    test_decision: Dict[str, Any] = {
        "priority": "p2",
        "style": {"mode": "guardian", "p3_enabled": True},
        "routing": {"target_agent": "@system"},
    }
    _apply_action(test_decision, "route_to = '@ceo'; priority = 'p0'; MODE: emergency")
    print(f"  Przed: priority=p2, style=guardian, routing=@system")
    print(f"  Po:    priority={test_decision['priority']}, "
          f"style={test_decision['style']['mode']}, "
          f"routing={test_decision['routing']['target_agent']}")

    print("\n" + "=" * 70)
    print("Self-Test zakończony.")
    print("=" * 70)
