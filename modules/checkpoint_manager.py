#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KK1 Core v2.0 — Checkpoint Manager (Snapshot/Restore).

Modul zarzadzajacy atomowymi snapshotami stanu systemu KK1 Core v2.0.
Obsluguje tworzenie, przywracanie, weryfikacje i eksport checkpointow
bazy danych SQLite oraz konfiguracji systemu.

Uzywa wylacznie biblioteki standardowej Python 3.
"""

from __future__ import annotations

import calendar
import glob
import hashlib
import json
import os
import re
import shutil
import tarfile
import tempfile
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any


# ---------------------------------------------------------------------------
# stale konfiguracyjne
# ---------------------------------------------------------------------------

_MAX_CHECKPOINTS: int = 50       # maksymalna liczba checkpointow (retention policy)
_MAX_AUTO_CHECKPOINTS: int = 20  # maksymalna liczba auto-checkpointow
_AUTO_CHECKPOINT_INTERVAL_S: int = 3600  # 60 minut miedzy auto-checkpointami

_DB_FILES: Tuple[str, ...] = (
    "belief_memory.db",
    "orchestrator.db",
    "improvement.db",
    "modules_manifests.db",
)
_CONFIG_FILE: str = "kk1_config.yaml"
_MANIFEST_FILE: str = "manifest.json"
_SAFETY_BACKUP_DIR: str = "_safety_backup"


# ---------------------------------------------------------------------------
# dane — Checkpoint
# ---------------------------------------------------------------------------

@dataclass
class Checkpoint:
    """Reprezentacja pojedynczego checkpointu systemu KK1 Core v2.0.

    Atrybuty:
        id: Unikalny identyfikator UUID checkpointu.
        timestamp: Czas utworzenia w formacie ISO 8601.
        label: Opis slowny checkpointu (np. "przed deployem R4").
        db_snapshots: Slownik {nazwa_db: sha256_pliku} z sumami kontrolnymi baz danych.
        config_snapshot: SHA-256 pliku konfiguracyjnego kk1_config.yaml.
        manifests_checksum: SHA-256 sumy wszystkich skopiowanych plikow manifestow.
        size_bytes: Laczny rozmiar checkpointu w bajtach.
        auto: True jesli checkpoint zostal utworzony automatycznie.
        restorable: True jesli wszystkie pliki checkpointa sa nienaruszone.
    """
    id: str
    timestamp: str
    label: str
    db_snapshots: Dict[str, str]
    config_snapshot: str
    manifests_checksum: str
    size_bytes: int
    auto: bool
    restorable: bool


# ---------------------------------------------------------------------------
# klasa glowna — CheckpointManager
# ---------------------------------------------------------------------------

class CheckpointManager:
    """Manager checkpointow dla KK1 Core v2.0.

    Odpowiada za atomowe tworzenie snapshotow, przywracanie stanu systemu,
    weryfikacje integralnosci oraz polityke retencji (retention policy).

    Atrybuty:
        db_dir: Katalog zrodlowy z plikami baz danych i konfiguracji.
        checkpoint_dir: Katalog docelowy do przechowywania snapshotow.

    Przyklad uzycia::

        >>> cm = CheckpointManager()
        >>> cp = cm.create(label="przed deployem R4")
        >>> cm.restore(cp.id)
        True
    """

    # ------------------------------------------------------------------
    # konstruktor
    # ------------------------------------------------------------------

    def __init__(
        self,
        db_dir: Optional[str] = None,
        checkpoint_dir: Optional[str] = None,
    ) -> None:
        """Inicjalizuje managera checkpointow.

        Args:
            db_dir: Katalog z plikami baz danych (.db) i konfiguracja.
                    Domyslnie ``~/.kk1-core-v2``.
            checkpoint_dir: Katalog do przechowywania checkpointow.
                            Domyslnie ``{db_dir}/checkpoints``.
        """
        if db_dir is None:
            db_dir = os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
        self.db_dir: str = os.path.abspath(db_dir)

        if checkpoint_dir is None:
            checkpoint_dir = os.path.join(self.db_dir, "checkpoints")
        self.checkpoint_dir: str = os.path.abspath(checkpoint_dir)

        # Upewnij sie ze katalogi istnieja
        try:
            os.makedirs(self.checkpoint_dir, exist_ok=True)
        except OSError as exc:
            raise RuntimeError(
                f"Nie mozna utworzyc katalogu checkpointow: {self.checkpoint_dir}"
            ) from exc

    # ==================================================================
    # METODY PUBLICZNE
    # ==================================================================

    def create(self, label: str = "", auto: bool = False) -> Checkpoint:
        """Tworzy nowy checkpoint — kopiuje wszystkie pliki .db i config.yaml.

        Procedura:
            1. Tworzy unikalny katalog dla checkpointa.
            2. Kopiuje atomowo kazdy plik bazy danych i konfiguracje.
            3. Oblicza SHA-256 kazdego skopiowanego pliku.
            4. Zapisuje ``manifest.json`` z metadanymi.
            5. Uruchamia polityke retencji (usun stare checkpointy).

        Args:
            label: Opis slowny checkpointu (np. "przed deployem R4").
            auto: True jesli checkpoint ma byc oznaczony jako automatyczny.

        Returns:
            Obiekt ``Checkpoint`` z wypelnionymi checksumami i metadanymi.

        Raises:
            RuntimeError: Gdy nie uda sie utworzyc katalogu lub skopiowac pliku.
        """
        checkpoint_id = str(uuid.uuid4())
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        ts_prefix = timestamp.replace("T", "_").replace(":", "-")
        dir_name = f"{ts_prefix}_{checkpoint_id[:8]}"
        cp_path = os.path.join(self.checkpoint_dir, dir_name)

        try:
            os.makedirs(cp_path, exist_ok=False)
        except OSError as exc:
            raise RuntimeError(f"Nie mozna utworzyc katalogu checkpointa: {cp_path}") from exc

        db_snapshots: Dict[str, str] = {}
        total_size: int = 0
        errors: List[str] = []

        # --- kopiowanie plikow baz danych ---
        for db_name in _DB_FILES:
            src = os.path.join(self.db_dir, db_name)
            if os.path.isfile(src):
                dst = os.path.join(cp_path, db_name)
                try:
                    self._copy_atomic(src, dst)
                    sha = self._sha256(dst)
                    db_snapshots[db_name] = sha
                    total_size += os.path.getsize(dst)
                except (OSError, IOError) as exc:
                    errors.append(f"{db_name}: {exc}")
            else:
                # Plik moze nie istniec w trakcie wczesnej fazy rozruchu —
                # zapisujemy pusty hash jako marker.
                db_snapshots[db_name] = ""

        # --- kopiowanie konfiguracji ---
        config_sha = ""
        config_src = os.path.join(self.db_dir, _CONFIG_FILE)
        if os.path.isfile(config_src):
            config_dst = os.path.join(cp_path, _CONFIG_FILE)
            try:
                self._copy_atomic(config_src, config_dst)
                config_sha = self._sha256(config_dst)
                total_size += os.path.getsize(config_dst)
            except (OSError, IOError) as exc:
                errors.append(f"{_CONFIG_FILE}: {exc}")

        # --- checksum manifestow (suma wszystkich plikow .db + config) ---
        manifests_sha = self._sha256_manifests(db_snapshots, config_sha)

        # --- budowa obiektu Checkpoint ---
        restorable = len(errors) == 0

        checkpoint = Checkpoint(
            id=checkpoint_id,
            timestamp=timestamp,
            label=label,
            db_snapshots=db_snapshots,
            config_snapshot=config_sha,
            manifests_checksum=manifests_sha,
            size_bytes=total_size,
            auto=auto,
            restorable=restorable,
        )

        # --- zapis manifestu ---
        manifest_path = os.path.join(cp_path, _MANIFEST_FILE)
        self._save_manifest(manifest_path, checkpoint)

        # --- polityka retencji ---
        self._apply_retention_policy()

        return checkpoint

    def restore(self, checkpoint_id: str) -> bool:
        """Przywraca stan systemu z wybranego checkpointa.

        Procedura bezpieczenstwa:
            1. Wyszukuje katalog checkpointa po UUID.
            2. Weryfikuje integralnosc plikow (SHA-256).
            3. Tworzy "safety backup" obecnego stanu.
            4. Kopiuje pliki z checkpointa do ``db_dir``.
            5. W przypadku awarii mozna odzyskac stan z safety backup.

        Args:
            checkpoint_id: UUID checkpointa do przywrocenia.

        Returns:
            True jesli przywrocenie powiodlo sie, False w przeciwnym razie.
        """
        cp_path = self._find_checkpoint_dir(checkpoint_id)
        if cp_path is None:
            return False

        # Weryfikacja przed przywroceniem
        ok, errors = self.verify(checkpoint_id)
        if not ok:
            return False

        # Safety backup obecnego stanu
        try:
            safety_dir = self._create_safety_backup()
        except (OSError, IOError):
            return False

        # Przywracanie plikow
        restored = 0
        expected = 0
        try:
            for db_name in _DB_FILES:
                src = os.path.join(cp_path, db_name)
                dst = os.path.join(self.db_dir, db_name)
                if os.path.isfile(src):
                    expected += 1
                    self._copy_atomic(src, dst)
                    restored += 1

            config_src = os.path.join(cp_path, _CONFIG_FILE)
            config_dst = os.path.join(self.db_dir, _CONFIG_FILE)
            if os.path.isfile(config_src):
                expected += 1
                self._copy_atomic(config_src, config_dst)
                restored += 1
        except (OSError, IOError):
            # Przywracanie nie powiodlo sie — probujemy cofnac z safety backup
            self._restore_from_safety_backup(safety_dir)
            return False

        return restored == expected

    def list_checkpoints(self) -> List[Checkpoint]:
        """Zwraca liste wszystkich checkpointow posortowana chronologicznie.

        Returns:
            Lista ``Checkpoint`` — najnowszy pierwszy.
        """
        checkpoints: List[Checkpoint] = []
        if not os.path.isdir(self.checkpoint_dir):
            return checkpoints

        for entry in os.listdir(self.checkpoint_dir):
            entry_path = os.path.join(self.checkpoint_dir, entry)
            if not os.path.isdir(entry_path):
                continue
            manifest_path = os.path.join(entry_path, _MANIFEST_FILE)
            if not os.path.isfile(manifest_path):
                continue
            cp = self._load_manifest(manifest_path)
            if cp is not None:
                # Aktualizuj pole restorable na podstawie biezacej weryfikacji
                ok, _ = self._verify_files(entry_path, cp)
                cp.restorable = ok
                checkpoints.append(cp)

        # Sortuj malejaco po timestamp (najnowszy pierwszy)
        checkpoints.sort(key=lambda c: c.timestamp, reverse=True)
        return checkpoints

    def verify(self, checkpoint_id: str) -> Tuple[bool, List[str]]:
        """Weryfikuje integralnosc checkpointa bez przywracania.

        Args:
            checkpoint_id: UUID checkpointa do weryfikacji.

        Returns:
            Krotka ``(czy_ok, lista_bledow)``.
        """
        cp_path = self._find_checkpoint_dir(checkpoint_id)
        if cp_path is None:
            return False, [f"Nie znaleziono checkpointa o ID: {checkpoint_id}"]

        manifest_path = os.path.join(cp_path, _MANIFEST_FILE)
        if not os.path.isfile(manifest_path):
            return False, ["Brak pliku manifest.json"]

        cp = self._load_manifest(manifest_path)
        if cp is None:
            return False, ["Nie mozna odczytac manifest.json"]

        return self._verify_files(cp_path, cp)

    def delete(self, checkpoint_id: str) -> bool:
        """Usuwa checkpoint wraz z jego katalogiem.

        Args:
            checkpoint_id: UUID checkpointa do usuniecia.

        Returns:
            True jesli checkpoint zostal usuniety, False jesli nie istnial.
        """
        cp_path = self._find_checkpoint_dir(checkpoint_id)
        if cp_path is None:
            return False

        try:
            shutil.rmtree(cp_path)
            return True
        except (OSError, IOError):
            return False

    def get_latest(self) -> Optional[Checkpoint]:
        """Zwraca najnowszy checkpoint lub ``None``.

        Returns:
            Najnowszy ``Checkpoint`` lub ``None`` gdy brak checkpointow.
        """
        checkpoints = self.list_checkpoints()
        return checkpoints[0] if checkpoints else None

    def auto_checkpoint(self) -> Optional[Checkpoint]:
        """Tworzy auto-checkpoint jesli nie byl tworzony w ciagu ostatnich 60 minut.

        Returns:
            ``Checkpoint`` jesli utworzony, ``None`` jesli za wczesnie.
        """
        checkpoints = self.list_checkpoints()
        auto_cps = [c for c in checkpoints if c.auto]

        if auto_cps:
            latest_auto = auto_cps[0]
            latest_ts = calendar.timegm(time.strptime(latest_auto.timestamp, "%Y-%m-%dT%H:%M:%S"))
            if (time.time() - latest_ts) < _AUTO_CHECKPOINT_INTERVAL_S:
                return None

        return self.create(label="auto-checkpoint", auto=True)

    def diff(self, checkpoint_id_1: str, checkpoint_id_2: str) -> Dict[str, Any]:
        """Porownuje dwa checkpointy.

        Args:
            checkpoint_id_1: UUID pierwszego checkpointa.
            checkpoint_id_2: UUID drugiego checkpointa.

        Returns:
            Slownik z roznicami: ``different_files``, ``size_delta_bytes``,
            ``size_delta_human``, ``timestamp_1``, ``timestamp_2``.
        """
        cp1 = self._load_checkpoint_by_id(checkpoint_id_1)
        cp2 = self._load_checkpoint_by_id(checkpoint_id_2)

        if cp1 is None or cp2 is None:
            return {
                "error": "Nie znaleziono jednego lub obu checkpointow",
                "different_files": [],
                "size_delta_bytes": 0,
                "size_delta_human": "0 B",
                "timestamp_1": "",
                "timestamp_2": "",
            }

        different_files: List[str] = []
        all_db_names = set(cp1.db_snapshots.keys()) | set(cp2.db_snapshots.keys())

        for db_name in all_db_names:
            if cp1.db_snapshots.get(db_name) != cp2.db_snapshots.get(db_name):
                different_files.append(db_name)

        if cp1.config_snapshot != cp2.config_snapshot:
            different_files.append(_CONFIG_FILE)

        size_delta = cp1.size_bytes - cp2.size_bytes

        return {
            "different_files": different_files,
            "size_delta_bytes": size_delta,
            "size_delta_human": self._human_readable_size(abs(size_delta)),
            "timestamp_1": cp1.timestamp,
            "timestamp_2": cp2.timestamp,
            "label_1": cp1.label,
            "label_2": cp2.label,
        }

    def export_checkpoint(self, checkpoint_id: str, output_path: str) -> str:
        """Eksportuje checkpoint jako archiwum ``.tar.gz``.

        Args:
            checkpoint_id: UUID checkpointa do wyeksportowania.
            output_path: Sciezka docelowa dla archiwum (z lub bez rozszerzenia .tar.gz).

        Returns:
            Sciezka do utworzonego archiwum.

        Raises:
            RuntimeError: Gdy checkpoint nie istnieje lub nie mozna utworzyc archiwum.
        """
        cp_path = self._find_checkpoint_dir(checkpoint_id)
        if cp_path is None:
            raise RuntimeError(f"Nie znaleziono checkpointa: {checkpoint_id}")

        if not output_path.endswith(".tar.gz"):
            output_path += ".tar.gz"

        output_path = os.path.abspath(output_path)
        output_dir = os.path.dirname(output_path)
        os.makedirs(output_dir, exist_ok=True)

        try:
            with tarfile.open(output_path, "w:gz") as tar:
                tar.add(cp_path, arcname=os.path.basename(cp_path))
        except (OSError, IOError) as exc:
            raise RuntimeError(f"Blad podczas tworzenia archiwum: {exc}") from exc

        return output_path

    def import_checkpoint(self, archive_path: str) -> str:
        """Importuje checkpoint z archiwum ``.tar.gz``.

        Args:
            archive_path: Sciezka do archiwum ``.tar.gz``.

        Returns:
            ID zaimportowanego checkpointa.

        Raises:
            RuntimeError: Gdy archiwum jest nieprawidlowe lub nie mozna go rozpakowac.
        """
        archive_path = os.path.abspath(archive_path)
        if not os.path.isfile(archive_path):
            raise RuntimeError(f"Nie znaleziono archiwum: {archive_path}")

        try:
            with tarfile.open(archive_path, "r:gz") as tar:
                # Wypakuj do katalogu tymczasowego
                with tempfile.TemporaryDirectory(prefix="kk1_import_") as tmpdir:
                    tar.extractall(path=tmpdir)
                    # Znajdz wypakowany katalog
                    entries = [e for e in os.listdir(tmpdir) if os.path.isdir(os.path.join(tmpdir, e))]
                    if not entries:
                        raise RuntimeError("Archiwum nie zawiera katalogu checkpointa")
                    extracted = os.path.join(tmpdir, entries[0])
                    manifest_src = os.path.join(extracted, _MANIFEST_FILE)
                    if not os.path.isfile(manifest_src):
                        raise RuntimeError("Brak manifest.json w archiwum")

                    cp = self._load_manifest(manifest_src)
                    if cp is None:
                        raise RuntimeError("Nieprawidlowy manifest.json w archiwum")

                    # Przenies do katalogu checkpointow
                    dest_dir = os.path.join(self.checkpoint_dir, os.path.basename(extracted))
                    if os.path.exists(dest_dir):
                        # Kolizja nazw — generuj nowa
                        new_name = f"{os.path.basename(extracted)}_{uuid.uuid4().hex[:6]}"
                        dest_dir = os.path.join(self.checkpoint_dir, new_name)

                    shutil.copytree(extracted, dest_dir)
                    return cp.id
        except tarfile.TarError as exc:
            raise RuntimeError(f"Blad podczas odczytu archiwum tar.gz: {exc}") from exc
        except (OSError, IOError) as exc:
            raise RuntimeError(f"Blad I/O podczas importu: {exc}") from exc

    def get_stats(self) -> Dict[str, Any]:
        """Zwraca statystyki checkpointow.

        Returns:
            Slownik z polami: ``total``, ``auto``, ``manual``,
            ``oldest_timestamp``, ``newest_timestamp``, ``total_size_mb``,
            ``restorable``, ``not_restorable``.
        """
        checkpoints = self.list_checkpoints()
        if not checkpoints:
            return {
                "total": 0,
                "auto": 0,
                "manual": 0,
                "oldest_timestamp": None,
                "newest_timestamp": None,
                "total_size_mb": 0.0,
                "restorable": 0,
                "not_restorable": 0,
            }

        auto_count = sum(1 for c in checkpoints if c.auto)
        manual_count = len(checkpoints) - auto_count
        restorable_count = sum(1 for c in checkpoints if c.restorable)
        total_size = sum(c.size_bytes for c in checkpoints)

        return {
            "total": len(checkpoints),
            "auto": auto_count,
            "manual": manual_count,
            "oldest_timestamp": checkpoints[-1].timestamp if checkpoints else None,
            "newest_timestamp": checkpoints[0].timestamp if checkpoints else None,
            "total_size_mb": round(total_size / (1024 * 1024), 2),
            "restorable": restorable_count,
            "not_restorable": len(checkpoints) - restorable_count,
        }

    # ==================================================================
    # METODY PRYWATNE (pomocnicze)
    # ==================================================================

    @staticmethod
    def _sha256(file_path: str) -> str:
        """Oblicza skrot SHA-256 pliku.

        Args:
            file_path: Sciezka do pliku.

        Returns:
            Hexdigest SHA-256 lub pusty string przy bledzie.
        """
        hasher = hashlib.sha256()
        try:
            with open(file_path, "rb") as fh:
                while True:
                    chunk = fh.read(65536)
                    if not chunk:
                        break
                    hasher.update(chunk)
        except (OSError, IOError):
            return ""
        return hasher.hexdigest()

    @staticmethod
    def _copy_atomic(src: str, dst: str) -> None:
        """Atomowo kopiuje plik uzywajac strategii "write-then-rename".

        Kopiuje najpierw do pliku tymczasowego w tym samym katalogu docelowym,
        a nastepnie wykonuje ``os.rename`` dla atomowosci.

        Args:
            src: Sciezka zrodlowa.
            dst: Sciezka docelowa.

        Raises:
            OSError: Gdy operacja kopiowania nie powiedzie sie.
        """
        dst_dir = os.path.dirname(dst)
        fd, tmp = tempfile.mkstemp(dir=dst_dir, prefix="._kk1_tmp_")
        try:
            os.close(fd)
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
        except Exception:
            # Posprzatanie w razie awarii
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _save_manifest(self, path: str, checkpoint: Checkpoint) -> None:
        """Zapisuje manifest checkpointa do pliku JSON.

        Args:
            path: Sciezka do pliku ``manifest.json``.
            checkpoint: Obiekt ``Checkpoint`` do serializacji.

        Raises:
            RuntimeError: Gdy zapis sie nie powiedzie.
        """
        data = {
            "id": checkpoint.id,
            "timestamp": checkpoint.timestamp,
            "label": checkpoint.label,
            "db_snapshots": checkpoint.db_snapshots,
            "config_snapshot": checkpoint.config_snapshot,
            "manifests_checksum": checkpoint.manifests_checksum,
            "size_bytes": checkpoint.size_bytes,
            "auto": checkpoint.auto,
            "restorable": checkpoint.restorable,
        }
        try:
            fd, tmp = tempfile.mkstemp(
                dir=os.path.dirname(path), prefix="._manifest_tmp_"
            )
            try:
                os.close(fd)
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, ensure_ascii=False, indent=2)
                os.replace(tmp, path)
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except (OSError, IOError) as exc:
            raise RuntimeError(f"Nie mozna zapisac manifestu: {path}") from exc

    @staticmethod
    def _load_manifest(path: str) -> Optional[Checkpoint]:
        """Odczytuje manifest checkpointa z pliku JSON.

        Args:
            path: Sciezka do pliku ``manifest.json``.

        Returns:
            Obiekt ``Checkpoint`` lub ``None`` przy bledzie.
        """
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return Checkpoint(
                id=data.get("id", ""),
                timestamp=data.get("timestamp", ""),
                label=data.get("label", ""),
                db_snapshots=data.get("db_snapshots", {}),
                config_snapshot=data.get("config_snapshot", ""),
                manifests_checksum=data.get("manifests_checksum", ""),
                size_bytes=data.get("size_bytes", 0),
                auto=data.get("auto", False),
                restorable=data.get("restorable", False),
            )
        except (OSError, IOError, json.JSONDecodeError, KeyError, TypeError):
            return None

    def _find_checkpoint_dir(self, checkpoint_id: str) -> Optional[str]:
        """Znajduje katalog checkpointa po jego UUID.

        Args:
            checkpoint_id: UUID do wyszukania.

        Returns:
            Sciezka do katalogu lub ``None``.
        """
        if not os.path.isdir(self.checkpoint_dir):
            return None

        # Sprobuj odczytac z kazdego podkatalogu manifest.json
        for entry in os.listdir(self.checkpoint_dir):
            entry_path = os.path.join(self.checkpoint_dir, entry)
            if not os.path.isdir(entry_path):
                continue
            manifest_path = os.path.join(entry_path, _MANIFEST_FILE)
            cp = self._load_manifest(manifest_path)
            if cp is not None and cp.id == checkpoint_id:
                return entry_path

        return None

    def _load_checkpoint_by_id(self, checkpoint_id: str) -> Optional[Checkpoint]:
        """Laduje obiekt Checkpoint po UUID.

        Args:
            checkpoint_id: UUID checkpointa.

        Returns:
            Obiekt ``Checkpoint`` lub ``None``.
        """
        cp_path = self._find_checkpoint_dir(checkpoint_id)
        if cp_path is None:
            return None
        manifest_path = os.path.join(cp_path, _MANIFEST_FILE)
        return self._load_manifest(manifest_path)

    def _verify_files(self, cp_path: str, cp: Checkpoint) -> Tuple[bool, List[str]]:
        """Weryfikuje pliki checkpointa porownujac SHA-256.

        Args:
            cp_path: Sciezka do katalogu checkpointa.
            cp: Obiekt ``Checkpoint`` z oczekiwanymi checksumami.

        Returns:
            Krotka ``(czy_ok, lista_bledow)``.
        """
        errors: List[str] = []

        for db_name, expected_sha in cp.db_snapshots.items():
            file_path = os.path.join(cp_path, db_name)
            if not os.path.isfile(file_path):
                if expected_sha:  # oczekiwano pliku ale go nie ma
                    errors.append(f"Brak pliku: {db_name}")
                continue
            actual_sha = self._sha256(file_path)
            if actual_sha != expected_sha:
                errors.append(
                    f"Niezgodnosc SHA-256: {db_name} "
                    f"(oczekiwano: {expected_sha[:16]}..., "
                    f"otrzymano: {actual_sha[:16]}...)"
                )

        # Weryfikacja konfiguracji
        config_path = os.path.join(cp_path, _CONFIG_FILE)
        if cp.config_snapshot:
            if not os.path.isfile(config_path):
                errors.append(f"Brak pliku: {_CONFIG_FILE}")
            else:
                actual_config_sha = self._sha256(config_path)
                if actual_config_sha != cp.config_snapshot:
                    errors.append(
                        f"Niezgodnosc SHA-256: {_CONFIG_FILE} "
                        f"(oczekiwano: {cp.config_snapshot[:16]}..., "
                        f"otrzymano: {actual_config_sha[:16]}...)"
                    )

        return len(errors) == 0, errors

    def _sha256_manifests(self, db_snapshots: Dict[str, str], config_sha: str) -> str:
        """Oblicza laczny skrot SHA-256 wszystkich manifestow.

        Tworzy deterministyczna reprezentacje slownika db_snapshots + config,
        a nastepnie oblicza z niej SHA-256.

        Args:
            db_snapshots: Slownik {nazwa_db: sha256}.
            config_sha: SHA-256 pliku konfiguracyjnego.

        Returns:
            Hexdigest SHA-256.
        """
        hasher = hashlib.sha256()
        # Deterministyczna serializacja — sortowane klucze
        payload = json.dumps(
            {"db": db_snapshots, "config": config_sha},
            sort_keys=True,
            ensure_ascii=True,
            separators=(",", ":"),
        )
        hasher.update(payload.encode("utf-8"))
        return hasher.hexdigest()

    def _apply_retention_policy(self) -> None:
        """Stosuje polityke retencji checkpointow.

        Reguly:
            * Maksymalnie ``_MAX_CHECKPOINTS`` (50) checkpointow ogolem.
            * Maksymalnie ``_MAX_AUTO_CHECKPOINTS`` (20) auto-checkpointow.
            * Przy przekroczeniu limitu ogolnego — usuwa najstarszy manualny.
            * Przy przekroczeniu limitu auto — usuwa najstarszy auto.
        """
        checkpoints = self.list_checkpoints()
        if not checkpoints:
            return

        # Usun nadmiarowe auto-checkpointy
        auto_cps = [c for c in checkpoints if c.auto]
        while len(auto_cps) > _MAX_AUTO_CHECKPOINTS:
            oldest = auto_cps.pop()
            self.delete(oldest.id)

        # Odswiez liste po ew. usunieciach
        checkpoints = self.list_checkpoints()

        # Usun najstarsze manualne jesli przekroczono limit ogolny
        while len(checkpoints) > _MAX_CHECKPOINTS:
            # Znajdz najstarszy manualny
            manual_cps = [c for c in checkpoints if not c.auto]
            if manual_cps:
                oldest_manual = manual_cps[-1]  # lista jest posortowana najnowszy-pierwszy
                self.delete(oldest_manual.id)
                checkpoints = self.list_checkpoints()
            else:
                # Same auto — usun najstarszy
                oldest = checkpoints[-1]
                self.delete(oldest.id)
                checkpoints = self.list_checkpoints()

    def _create_safety_backup(self) -> str:
        """Tworzy bezpieczna kopie obecnego stanu db_dir.

        Returns:
            Sciezka do katalogu safety backup.

        Raises:
            OSError: Gdy nie mozna utworzyc kopii.
        """
        ts = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
        safety_dir = os.path.join(
            self.checkpoint_dir, f"{_SAFETY_BACKUP_DIR}_{ts}"
        )
        os.makedirs(safety_dir, exist_ok=True)

        for db_name in _DB_FILES:
            src = os.path.join(self.db_dir, db_name)
            if os.path.isfile(src):
                dst = os.path.join(safety_dir, db_name)
                self._copy_atomic(src, dst)

        config_src = os.path.join(self.db_dir, _CONFIG_FILE)
        if os.path.isfile(config_src):
            config_dst = os.path.join(safety_dir, _CONFIG_FILE)
            self._copy_atomic(config_src, config_dst)

        return safety_dir

    def _restore_from_safety_backup(self, safety_dir: str) -> bool:
        """Przywraca stan z safety backup po nieudanym restore.

        Args:
            safety_dir: Sciezka do katalogu safety backup.

        Returns:
            True jesli przywrocenie powiodlo sie.
        """
        if not os.path.isdir(safety_dir):
            return False

        try:
            for db_name in _DB_FILES:
                src = os.path.join(safety_dir, db_name)
                dst = os.path.join(self.db_dir, db_name)
                if os.path.isfile(src):
                    self._copy_atomic(src, dst)

            config_src = os.path.join(safety_dir, _CONFIG_FILE)
            config_dst = os.path.join(self.db_dir, _CONFIG_FILE)
            if os.path.isfile(config_src):
                self._copy_atomic(config_src, config_dst)
            return True
        except (OSError, IOError):
            return False

    @staticmethod
    def _human_readable_size(size_bytes: int) -> str:
        """Konwertuje rozmiar w bajtach na czytelna postac.

        Args:
            size_bytes: Rozmiar w bajtach.

        Returns:
            Sformatowany string (np. "1.5 MB").
        """
        if size_bytes < 1024:
            return f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        elif size_bytes < 1024 * 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.1f} MB"
        else:
            return f"{size_bytes / (1024 * 1024 * 1024):.1f} GB"
