"""W0 — Data Ingestion Engine.

Warstwa W0 systemu KK1 Core v2.0. Odpowiedzialna za przyjmowanie,
sanitację i wstępne przetwarzanie wszystkich danych wejściowych.

Manifest: "Decyzja = wpływ", "Styl = tożsamość".
W0 nie decyduje — przygotowuje materiał do decyzji.
"""

from __future__ import annotations

import csv
import html
import json
import os
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


class SourceType(str, Enum):
    """Typy źródeł danych akceptowane przez W0."""

    WEBHOOK = "webhook"
    RAW_TEXT = "raw_text"
    AUDIO_TRANSCRIPT = "audio_transcript"
    MARKDOWN = "markdown"
    CSV_ROW = "csv_row"
    FILE_UPLOAD = "file_upload"


@dataclass
class ExtractedEntities:
    """Encje wyekstrahowane z tekstu przez W0."""

    dates: List[str] = field(default_factory=list)
    emails: List[str] = field(default_factory=list)
    urls: List[str] = field(default_factory=list)
    amounts: List[str] = field(default_factory=list)
    mentions: List[str] = field(default_factory=list)


@dataclass
class IngestedData:
    """Wyjście z W0 — wejście do W1 (i FUKO-FLOW).

    "Nie pytam o zgodę — koduję zgodność."
    Każdy fragment danych przechodzący przez W0 otrzymuje pełną
    sygnaturę: język, pilność, złożoność, encje.
    """

    source: SourceType
    raw_content: str  # oryginalne, niezmienione
    clean_content: str  # po sanitizerze
    timestamp: str  # ISO 8601
    urgency_score: float  # 0.0 - 10.0
    urgency_flag: bool  # True jeśli urgency_score >= 7.0
    entities: ExtractedEntities
    language: str  # "pl", "en", "unknown"
    word_count: int
    complexity_hint: float  # 0.0 - 10.0 (szacunek dla FUKO)
    metadata: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Pomocniczy stripper HTML (stdlib)
# ---------------------------------------------------------------------------


class _HTMLStripper(HTMLParser):
    """Prosty parser usuwający tagi HTML — tylko stdlib."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text_parts: List[str] = []

    def handle_data(self, data: str) -> None:
        self.text_parts.append(data)

    def get_text(self) -> str:
        return "".join(self.text_parts)


# ---------------------------------------------------------------------------
# Główna klasa: DataIngestionEngine
# ---------------------------------------------------------------------------


class DataIngestionEngine:
    """W0 — Wielki Odkurzacz. Surowe dane → Czyste dane.

    Filozofia: "Nie pytam o zgodę — koduję zgodność."
    W0 nie decyduje — przygotowuje materiał do decyzji.

    Akceptuje tekst, webhooki, transkrypcje audio, markdown,
    wiersze CSV i pliki. Zwraca ustrukturyzowane ``IngestedData``.
    """

    URGENCY_KEYWORDS: Dict[str, float] = {
        "pilne": 8.0,
        "awaria": 9.5,
        "kryzys": 9.0,
        "natychmiast": 9.0,
        "emergency": 9.0,
        "fatal": 10.0,
        "crash": 9.0,
        "nie dziala": 8.5,
        "pilnie": 8.0,
        "asap": 7.5,
        "teraz": 7.0,
        "szybko": 6.5,
        "urgent": 8.0,
        "critical": 9.0,
        "down": 8.5,
        "broken": 7.5,
    }

    # Heurystyka językowa
    _POLISH_CHARS_PATTERN = re.compile(r"[ąęćłńóśźżĄĘĆŁŃÓŚŹŻ]")
    _ENGLISH_STOP_WORDS: frozenset[str] = frozenset(
        {
            "the", "be", "to", "of", "and", "a", "in", "that", "have",
            "i", "it", "for", "not", "on", "with", "he", "as", "you",
            "do", "at", "this", "but", "his", "by", "from", "they",
            "we", "say", "her", "she", "or", "an", "will", "my",
            "one", "all", "would", "there", "their", "what", "so",
            "up", "out", "if", "about", "who", "get", "which", "go",
            "me", "when", "make", "can", "like", "time", "no", "just",
            "him", "know", "take", "people", "into", "year", "your",
            "good", "some", "could", "them", "see", "other", "than",
            "then", "now", "look", "only", "come", "its", "over",
            "think", "also", "back", "after", "use", "two", "how",
            "our", "work", "first", "well", "way", "even", "new",
            "want", "because", "any", "these", "give", "day", "most",
            "us", "is", "was", "are", "were", "has", "had", "did",
        }
    )

    def __init__(self, db_path: Optional[str] = None) -> None:
        """Inicjalizacja silnika W0 z opcjonalną ścieżką do SQLite.

        Args:
            db_path: Ścieżka do pliku SQLite z ingestion_log.
                     Domyślnie: ~/.kk1-core-v2/ingestion_log.db
        """
        if db_path is None:
            home = Path.home()
            default_dir = home / ".kk1-core-v2"
            default_dir.mkdir(parents=True, exist_ok=True)
            self.db_path: str = str(default_dir / "ingestion_log.db")
        else:
            self.db_path = db_path
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)

        self._init_db()

    # === Inicjalizacja bazy ===

    def _init_db(self) -> None:
        """Tworzy tabelę ingestion_log jeśli nie istnieje."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ingestion_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    source TEXT NOT NULL,
                    raw_len INTEGER NOT NULL,
                    clean_len INTEGER NOT NULL,
                    urgency_score REAL NOT NULL,
                    language TEXT NOT NULL,
                    word_count INTEGER NOT NULL,
                    complexity_hint REAL NOT NULL
                )
                """
            )
            conn.commit()

    # === 6 handlerów wejść ===

    def normalize_webhook(
        self, payload: dict, source_name: str = "webhook"
    ) -> IngestedData:
        """Wyciąga czysty tekst z JSON webhooka (np. Zapier, Slack).

        "Zmieniam systemy, zanim zmienią mnie" — webhook to tylko kolejne
        źródło surowych danych, które muszą przejść przez ten sam pipeline.

        Args:
            payload: Słownik z payloadem JSON.
            source_name: Nazwa źródła do metadanych.

        Returns:
            IngestedData po pełnym pipeline.
        """
        raw_text = self._recursive_extract_strings(payload)
        meta = {"webhook_source": source_name, "payload_keys": list(payload.keys())}
        return self._full_pipeline(
            raw=raw_text, source=SourceType.WEBHOOK, meta=meta
        )

    def normalize_raw_text(self, text: str, source: str = "user") -> IngestedData:
        """Standaryzacja zwykłego tekstu.

        Podstawowy wejście systemu — użytkownik wpisuje tekst,
        W0 robi z tego ustrukturyzowany materiał do decyzji.

        Args:
            text: Surowy tekst od użytkownika.
            source: Etykieta źródła (np. 'user', 'api').

        Returns:
            IngestedData po pełnym pipeline.
        """
        meta = {"input_source": source}
        return self._full_pipeline(
            raw=text, source=SourceType.RAW_TEXT, meta=meta
        )

    def normalize_audio_transcript(self, text: str) -> IngestedData:
        """Czyści transkrypcję audio.

        Usuwa 'yyy', 'eee', pauzy '[...]', powtórzenia.
        "Styl = tożsamość" — nawet zeznania głosowe muszą być czyste.

        Args:
            text: Surowa transkrypcja audio.

        Returns:
            IngestedData po pełnym pipeline.
        """
        # Wstępne czyszczenie surowego tekstu
        cleaned = text
        # Usuń dźwiękowe śmieci
        cleaned = re.sub(r"\b(y+|e+)\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\[\.\.\.\]", " ", cleaned)
        cleaned = re.sub(r"\(\.\.\.\)", " ", cleaned)
        # Usuń powtórzenia: słowo słowo → słowo (max 2 razy)
        cleaned = re.sub(r"\b(\w+)(\s+\1){2,}\b", r"\1", cleaned, flags=re.IGNORECASE)
        # Zwielokrotnione spacje
        cleaned = re.sub(r"\s+", " ", cleaned)

        meta = {"transcript_pre_cleaned": True}
        return self._full_pipeline(
            raw=cleaned, source=SourceType.AUDIO_TRANSCRIPT, meta=meta
        )

    def normalize_markdown(self, text: str) -> IngestedData:
        """Konwertuje markdown na plain text.

        Usuwa #, *, `, linki → tekst. "Decyzja = wpływ" — formatowanie
        to tylko szum informacyjny, treść jest kluczowa.

        Args:
            text: Tekst w formacie Markdown.

        Returns:
            IngestedData po pełnym pipeline.
        """
        # Usuń nagłówki: ### Title → Title (z uwzględnieniem wcięć)
        clean = re.sub(r"^\s*#{1,6}\s+", "", text, flags=re.MULTILINE)
        # Pogrubienie/kursywa
        clean = re.sub(r"(\*\*|__)(.+?)\1", r"\2", clean)
        clean = re.sub(r"(\*|_)(.+?)\1", r"\2", clean)
        # Inline code → zawartość
        clean = re.sub(r"`([^`]+)`", r"\1", clean)
        # Bloki kodu — usuń znaczniki ```
        clean = re.sub(r"```[\w]*\n?", "", clean)
        clean = re.sub(r"```", "", clean)
        # Linki [text](url) → text
        clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", clean)
        # Obrazki ![alt](url) → alt
        clean = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", clean)
        # Listy: - item, * item, 1. item
        clean = re.sub(r"^[\s]*[-*]\s+", "", clean, flags=re.MULTILINE)
        clean = re.sub(r"^\s*\d+\.\s+", "", clean, flags=re.MULTILINE)
        # Cytaty blokowe >
        clean = re.sub(r"^>\s?", "", clean, flags=re.MULTILINE)
        # Horizontal rules
        clean = re.sub(r"^---+\s*$", "", clean, flags=re.MULTILINE)
        # Zwielokrotnione spacje
        clean = re.sub(r"\s+", " ", clean)

        meta = {"markdown_processed": True}
        return self._full_pipeline(
            raw=clean, source=SourceType.MARKDOWN, meta=meta
        )

    def normalize_csv_row(self, row: dict, headers: list) -> IngestedData:
        """Konwertuje wiersz CSV na tekst do przetworzenia.

        Każda komórka CSV to potencjalna zmienna decyzyjna.
        "Nie pytam o zgodę — koduję zgodność."

        Args:
            row: Słownik reprezentujący wiersz (header → value).
            headers: Lista nagłówków kolumn.

        Returns:
            IngestedData po pełnym pipeline.
        """
        parts: List[str] = []
        for h in headers:
            val = row.get(h, "")
            parts.append(f"{h}: {val}")
        raw_text = " | ".join(parts)

        meta = {"csv_headers": headers, "csv_row_keys": list(row.keys())}
        return self._full_pipeline(
            raw=raw_text, source=SourceType.CSV_ROW, meta=meta
        )

    def ingest_file(self, file_path: str, mime_type: Optional[str] = None) -> IngestedData:
        """Ingestuje plik z dysku (txt, md, csv).

        Plik to tylko pojemnik — to co w środku decyduje o wpływie.

        Args:
            file_path: Ścieżka do pliku.
            mime_type: Opcjonalny MIME type.

        Returns:
            IngestedData po pełnym pipeline.

        Raises:
            FileNotFoundError: Gdy plik nie istnieje.
            ValueError: Gdy typ pliku nie jest obsługiwany.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Plik nie istnieje: {file_path}")

        suffix = path.suffix.lower()
        raw_bytes = path.read_bytes()

        # Detekcja kodowania: spróbuj utf-8, potem latin-1
        try:
            raw_text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raw_text = raw_bytes.decode("latin-1")

        meta = {
            "file_name": path.name,
            "file_size": path.stat().st_size,
            "mime_type": mime_type or f"text/{suffix.lstrip('.')}",
        }

        if suffix == ".csv":
            # Dla CSV — sparsuj pierwszy wiersz
            lines = raw_text.splitlines()
            if len(lines) < 2:
                raise ValueError("Plik CSV musi mieć przynajmniej nagłówek i jeden wiersz")
            reader = csv.DictReader(lines)
            first_row = next(reader, None)
            if first_row is None:
                raise ValueError("Pusty plik CSV")
            return self.normalize_csv_row(first_row, list(first_row.keys()))
        elif suffix in (".md", ".markdown"):
            return self._full_pipeline(
                raw=raw_text, source=SourceType.FILE_UPLOAD, meta=meta
            )
        elif suffix in (".txt", ""):
            return self._full_pipeline(
                raw=raw_text, source=SourceType.FILE_UPLOAD, meta=meta
            )
        else:
            raise ValueError(
                f"Nieobsługiwany typ pliku: {suffix}. "
                "Obsługiwane: .txt, .md, .csv"
            )

    # === Wewnętrzny pipeline ===

    def _full_pipeline(
        self, raw: str, source: SourceType, meta: Optional[dict] = None
    ) -> IngestedData:
        """Pełny pipeline: sanitize → entities → language → urgency → complexity.

        Kolejność ma znaczenie — każdy krok przygotowuje materiał
        dla kolejnego. "W0 nie decyduje — przygotowuje materiał do decyzji."

        Args:
            raw: Surowy tekst.
            source: Typ źródła.
            meta: Opcjonalne dodatkowe metadane.

        Returns:
            Gotowy obiekt IngestedData.
        """
        meta = meta or {}

        # 1. Sanitacja
        clean = self._sanitize(raw)

        # 2. Encje
        entities = self._extract_entities(clean)

        # 3. Język
        lang = self._detect_language(clean)

        # 4. Urgencja
        urgency = self._detect_urgency(clean)

        # 5. Złożoność
        complexity = self._estimate_complexity(clean)

        # 6. Zbuduj obiekt
        data = IngestedData(
            source=source,
            raw_content=raw,
            clean_content=clean,
            timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            urgency_score=round(urgency, 2),
            urgency_flag=urgency >= 7.0,
            entities=entities,
            language=lang,
            word_count=len(clean.split()),
            complexity_hint=round(complexity, 2),
            metadata=meta,
        )

        # 7. Logowanie
        self.log_ingestion(data)

        return data

    # === Metody pomocnicze pipeline ===

    def _sanitize(self, text: str) -> str:
        """HTML strip, encoding fix, whitespace normalize, trim.

        "Styl = tożsamość" — nawet surowe dane muszą być reprezentatywne.

        Args:
            text: Surowy tekst.

        Returns:
            Oczysczony tekst.
        """
        # Strip HTML tags
        stripper = _HTMLStripper()
        try:
            stripper.feed(text)
            text = stripper.get_text()
        except Exception:
            # W razie błędu parsera — fallback na regex
            text = re.sub(r"<[^>]+>", "", text)

        # Decode HTML entities (&amp; → &, &lt; → <)
        text = html.unescape(text)

        # Unicode normalization
        text = unicodedata.normalize("NFKC", text)

        # Collapse whitespace
        text = re.sub(r"\s+", " ", text)

        # Trim
        return text.strip()

    def _extract_entities(self, text: str) -> ExtractedEntities:
        """Regex: daty, e-maile, URL-e, kwoty, @wzmianki.

        Encje to surowe dane dla wyższych warstw —
        W0 je tylko wyławia, nie interpretuje.

        Args:
            text: Oczysczony tekst.

        Returns:
            ExtractedEntities z wypełnionymi listami.
        """
        entities = ExtractedEntities()

        # Daty: DD-MM-YYYY, DD/MM/YYYY, YYYY-MM-DD
        entities.dates = re.findall(
            r"\b(?:\d{2}[/-]\d{2}[/-]\d{4}|\d{4}[/-]\d{2}[/-]\d{2})\b", text
        )

        # E-maile
        entities.emails = re.findall(
            r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b", text
        )

        # URL-e (http/s, ftp)
        entities.urls = re.findall(
            r"https?://[^\s]+|ftp://[^\s]+", text, flags=re.IGNORECASE
        )

        # Kwoty: liczba + waluta (PLN, USD, EUR, zł, $, €)
        entities.amounts = re.findall(
            r"\b\d+(?:[.,]\d{1,2})?\s*(?:PLN|USD|EUR|zł|ZŁ|\$|€)\b",
            text,
            flags=re.IGNORECASE,
        ) + re.findall(
            r"\b(?:PLN|USD|EUR|zł|ZŁ|\$|€)\s*\d+(?:[.,]\d{1,2})?\b",
            text,
            flags=re.IGNORECASE,
        )

        # Wzmianki @user
        entities.mentions = re.findall(r"@\w+", text)

        return entities

    def _detect_language(self, text: str) -> str:
        """Prosty heurystyk językowy.

        Sprawdza częstotliwość polskich znaków i angielskich słów stop.
        "Decyzja = wpływ" — język determinuje styl decyzyjny.

        Args:
            text: Oczysczony tekst.

        Returns:
            "pl", "en", lub "unknown".
        """
        lowered = text.lower()
        words = re.findall(r"\b\w+\b", lowered)

        if not words:
            return "unknown"

        # Polskie znaki
        polish_char_count = len(self._POLISH_CHARS_PATTERN.findall(text))
        polish_ratio = polish_char_count / len(text) if text else 0

        # Angielskie stop words
        stop_hits = sum(1 for w in words if w in self._ENGLISH_STOP_WORDS)
        stop_ratio = stop_hits / len(words) if words else 0

        if polish_ratio > 0.02:
            return "pl"
        if stop_ratio > 0.08:
            return "en"
        if polish_char_count > 0:
            return "pl"
        return "unknown"

    def _detect_urgency(self, text: str) -> float:
        """Keyword matching + heurystyka pilności.

        "Zmieniam systemy, zanim zmienią mnie" — kryzys wykrywam
        zanim ktokolwiek zdąży o nim powiedzieć.

        Args:
            text: Oczysczony tekst.

        Returns:
            Wynik pilności 0.0–10.0.
        """
        lowered = text.lower()
        score = 0.0

        # Keyword matching — max score z dopasowanych słów
        for keyword, value in self.URGENCY_KEYWORDS.items():
            if keyword in lowered:
                score = max(score, value)

        # Bonus za CAPS LOCK
        letters_only = re.findall(r"[A-Za-z]", text)
        if letters_only:
            caps_count = sum(1 for c in letters_only if c.isupper())
            caps_ratio = caps_count / len(letters_only)
            if caps_ratio > 0.30:
                score += 1.0

        # Bonus za wykrzykniki
        excl_count = text.count("!")
        score += min(excl_count * 0.5, 2.0)

        return min(score, 10.0)

    def _estimate_complexity(self, text: str) -> float:
        """Szacuje złożoność dla FUKO.

        Im bardziej złożone wejście, tym bardziej złożona decyzja.
        "Decyzja = wpływ" — złożoność wejścia proporcjonalna do wpływu wyjścia.

        Args:
            text: Oczysczony tekst.

        Returns:
            Szacowana złożoność 0.0–10.0.
        """
        words = re.findall(r"\b\w+\b", text)
        word_count = len(words)
        score = 0.0

        # Długość tekstu
        if word_count > 200:
            score += 3.0
        elif word_count > 100:
            score += 2.0
        elif word_count > 50:
            score += 1.0

        # Średnia długość słowa
        if words:
            avg_len = sum(len(w) for w in words) / len(words)
            if avg_len > 8:
                score += 2.0
            elif avg_len > 6:
                score += 1.0

        # Znaki specjalne
        special_chars = len(re.findall(r"[%$#@]", text))
        if special_chars > 5:
            score += 1.0

        return min(score, 10.0)

    # === Pomocnicze: ekstrakcja z payloadu ===

    @staticmethod
    def _recursive_extract_strings(obj: Any, max_depth: int = 10) -> str:
        """Rekurencyjnie wyciąga wszystkie stringi z dict/list.

        Args:
            obj: Obiekt JSON (dict, list, str, ...).
            max_depth: Maksymalna głębokość rekursji.

        Returns:
            Połączony tekst ze wszystkich stringów.
        """
        if max_depth <= 0:
            return ""
        if isinstance(obj, str):
            return obj + " "
        if isinstance(obj, dict):
            return "".join(
                DataIngestionEngine._recursive_extract_strings(v, max_depth - 1)
                for v in obj.values()
            )
        if isinstance(obj, list):
            return "".join(
                DataIngestionEngine._recursive_extract_strings(item, max_depth - 1)
                for item in obj
            )
        if isinstance(obj, (int, float, bool)):
            return str(obj) + " "
        return ""

    # === Persistencja ===

    def log_ingestion(self, data: IngestedData) -> str:
        """Zapisuje log do SQLite (audit trail dla ProtocolEngine).

        "Nie pytam o zgodę — koduję zgodność." — każde wejście
        zostawia ślad, który można audytować.

        Args:
            data: Obiekt IngestedData do zalogowania.

        Returns:
            ID wiersza w SQLite.
        """
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO ingestion_log
                (timestamp, source, raw_len, clean_len, urgency_score,
                 language, word_count, complexity_hint)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data.timestamp,
                    data.source.value,
                    len(data.raw_content),
                    len(data.clean_content),
                    data.urgency_score,
                    data.language,
                    data.word_count,
                    data.complexity_hint,
                ),
            )
            conn.commit()
            row_id = str(cursor.lastrowid)
        return row_id

    def get_ingestion_stats(self) -> Dict[str, Any]:
        """Statystyki ingestion — widok z lotu ptaka.

        "Decyzja = wpływ" — zanim podejmę decyzję, patrzę na dane.

        Returns:
            Słownik ze statystykami: total_ingested, by_source,
            avg_urgency, avg_complexity, today_count.
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # Total
            cursor.execute("SELECT COUNT(*) FROM ingestion_log")
            total = cursor.fetchone()[0]

            # By source
            cursor.execute(
                "SELECT source, COUNT(*) as cnt FROM ingestion_log GROUP BY source"
            )
            by_source = {row["source"]: row["cnt"] for row in cursor.fetchall()}

            # Averages
            cursor.execute(
                """
                SELECT AVG(urgency_score) as avg_urgency,
                       AVG(complexity_hint) as avg_complexity
                FROM ingestion_log
                """
            )
            row = cursor.fetchone()
            avg_urgency = row["avg_urgency"] if row else 0.0
            avg_complexity = row["avg_complexity"] if row else 0.0

            # Today count
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            cursor.execute(
                "SELECT COUNT(*) FROM ingestion_log WHERE timestamp LIKE ?",
                (f"{today}%",),
            )
            today_count = cursor.fetchone()[0]

        return {
            "total_ingested": total,
            "by_source": by_source,
            "avg_urgency": round(avg_urgency or 0.0, 2),
            "avg_complexity": round(avg_complexity or 0.0, 2),
            "today_count": today_count,
        }

    def get_recent_ingestions(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Ostatnie N ingestions (dla dashboard).

        "Styl = tożsamość" — nawet logi muszą być eleganckie i czytelne.

        Args:
            limit: Maksymalna liczba wierszy.

        Returns:
            Lista słowników z ostatnimi rekordami.
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                """
                SELECT * FROM ingestion_log
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = cursor.fetchall()
            return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Demo — test wszystkich 6 handlerów
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 60)
    print("KK1 Core v2.0 — W0: Data Ingestion Engine")
    print("Manifest: 'Decyzja = wpływ', 'Styl = tożsamość'")
    print("W0 nie decyduje — przygotowuje materiał do decyzji.")
    print("=" * 60)

    # Tymczasowa baza w pamięci na potrzeby demo
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_db = tmp.name

    engine = DataIngestionEngine(db_path=tmp_db)

    # --- 1. RAW_TEXT ---
    print("\n--- 1. RAW_TEXT ---")
    result = engine.normalize_raw_text(
        "Hej, mamy PILNE zadanie! Deadline to 15-09-2025. "
        "Kontakt: jan@example.com. Budżet: 5000 PLN. @ania",
        source="user",
    )
    print(f"  source={result.source.value}, lang={result.language}")
    print(f"  urgency={result.urgency_score}, flag={result.urgency_flag}")
    print(f"  complexity={result.complexity_hint}, words={result.word_count}")
    print(f"  entities={result.entities}")

    # --- 2. MARKDOWN ---
    print("\n--- 2. MARKDOWN ---")
    md = """
    # Kryzysowy Plan Awaryjny

    Mamy **awarię** systemu! Kontakt: `support@firma.pl`.

    - Krok 1: Zrestartuj serwer
    - Krok 2: Napisz do @admin

    Więcej: [dokumentacja](https://docs.firma.pl/help)

    Koszt: ~10 000 PLN. Deadline: 2025-12-01!
    """
    result = engine.normalize_markdown(md)
    print(f"  source={result.source.value}, lang={result.language}")
    print(f"  urgency={result.urgency_score}, flag={result.urgency_flag}")
    print(f"  clean_len={len(result.clean_content)}")
    print(f"  clean_preview={result.clean_content[:120]}...")

    # --- 3. WEBHOOK ---
    print("\n--- 3. WEBHOOK ---")
    payload = {
        "event": "ticket.created",
        "data": {
            "title": "AWARIA produkcji!!!",
            "body": "System nie dziala od 2h. Kontakt: boss@firma.pl",
            "priority": "critical",
        },
        "meta": {"source": "jira"},
    }
    result = engine.normalize_webhook(payload, source_name="jira")
    print(f"  source={result.source.value}, lang={result.language}")
    print(f"  urgency={result.urgency_score}, flag={result.urgency_flag}")
    print(f"  entities.emails={result.entities.emails}")

    # --- 4. AUDIO_TRANSCRIPT ---
    print("\n--- 4. AUDIO_TRANSCRIPT ---")
    transcript = (
        "Yyy witam, eee chciałem zgłosić yyy awarię, "
        "eee bo system nie dziala od rana, [...] "
        "pilne pilne pilne, zadzwoń na 123-456-789"
    )
    result = engine.normalize_audio_transcript(transcript)
    print(f"  source={result.source.value}, lang={result.language}")
    print(f"  urgency={result.urgency_score}, flag={result.urgency_flag}")
    print(f"  clean_preview={result.clean_content[:100]}...")

    # --- 5. CSV_ROW ---
    print("\n--- 5. CSV_ROW ---")
    row = {
        "Nazwa": "Projekt Alpha",
        "Status": "kryzys",
        "Budzet": "50000 PLN",
        "Kierownik": "kowalski@firma.pl",
        "Deadline": "01-11-2025",
    }
    headers = ["Nazwa", "Status", "Budzet", "Kierownik", "Deadline"]
    result = engine.normalize_csv_row(row, headers)
    print(f"  source={result.source.value}, lang={result.language}")
    print(f"  urgency={result.urgency_score}, flag={result.urgency_flag}")
    print(f"  complexity={result.complexity_hint}")
    print(f"  entities={result.entities}")

    # --- 6. FILE_UPLOAD (tworzymy tymczasowy plik) ---
    print("\n--- 6. FILE_UPLOAD (plik .txt) ---")
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", delete=False, encoding="utf-8"
    ) as f:
        f.write(
            "NATYCHMIAST! System produkcyjny padł.\n"
            "Kontakt: devops@example.com\n"
            "Koszt awarii: 100000 PLN / dzień.\n"
            "Więcej info: https://monitoring.example.com/alerts/123\n"
            "@devops @oncall"
        )
        tmp_file = f.name

    result = engine.ingest_file(tmp_file, mime_type="text/plain")
    print(f"  source={result.source.value}, lang={result.language}")
    print(f"  urgency={result.urgency_score}, flag={result.urgency_flag}")
    print(f"  complexity={result.complexity_hint}")
    print(f"  entities={result.entities}")

    # Czyszczenie pliku tymczasowego
    os.unlink(tmp_file)

    # --- STATYSTYKI ---
    print("\n" + "=" * 60)
    print("STATYSTYKI INGESTION")
    print("=" * 60)
    stats = engine.get_ingestion_stats()
    for key, value in stats.items():
        print(f"  {key}: {value}")

    print("\n" + "=" * 60)
    print("OSTATNIE INGESTIONS (ostatnie 3)")
    print("=" * 60)
    recent = engine.get_recent_ingestions(limit=3)
    for r in recent:
        print(f"  #{r['id']} | {r['source']} | urg={r['urgency_score']} | {r['timestamp']}")

    # Czyszczenie bazy tymczasowej
    os.unlink(tmp_db)

    print("\n" + "=" * 60)
    print("DEMO ZAKOŃCZONE. Wszystkie 6 handlerów przetestowane.")
    print("='Zmieniam systemy, zanim zmienią mnie'=")
    print("=" * 60)
