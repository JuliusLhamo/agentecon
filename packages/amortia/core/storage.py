"""Persistent voucher and channel ledger storage for amortia.proxy (Memory, SQLite WAL, PostgreSQL).

Large uint256 wei / token base-unit integers are serialized as TEXT in SQL backends to avoid
signed 64-bit integer overflow on balances > 2^63 - 1 (~9.22 ETH).
"""

from __future__ import annotations

import sqlite3
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from web3 import Web3

from amortia.core.schemas import CumulativeVoucher


@dataclass
class ChannelLedgerRecord:
    """Persistent state for one (client, channel_id) payment channel."""

    latest_voucher: CumulativeVoucher
    cumulative_metered_wei: int = 0
    last_settled_wei: int = 0
    token_address: str = ""
    updated_at: int = 0

    @property
    def key(self) -> tuple[str, int]:
        return (Web3.to_checksum_address(self.latest_voucher.client), self.latest_voucher.channel_id)

    @property
    def unsettled_wei(self) -> int:
        return max(0, self.cumulative_metered_wei - self.last_settled_wei)


class VoucherStore(ABC):
    """Abstract persistence backend for amortia.proxy channel vouchers."""

    backend_name: str = "abstract"

    @abstractmethod
    def get(self, client: str, channel_id: int) -> ChannelLedgerRecord | None:
        """Fetch a single channel record by (client, channel_id)."""

    @abstractmethod
    def upsert(self, record: ChannelLedgerRecord) -> None:
        """Atomically insert or update a channel voucher record."""

    @abstractmethod
    def mark_settled(self, client: str, channel_id: int, settled_wei: int) -> None:
        """Advance last_settled_wei for a channel after confirmed on-chain settlement."""

    @abstractmethod
    def list_all(self) -> list[ChannelLedgerRecord]:
        """Return all stored channel records."""

    def list_pending(self) -> list[ChannelLedgerRecord]:
        """Return all channels with unsettled cumulative balance."""
        return [r for r in self.list_all() if r.cumulative_metered_wei > r.last_settled_wei]

    def close(self) -> None:
        """Release underlying connections if any."""


class InMemoryVoucherStore(VoucherStore):
    """Fast in-process dictionary backend (default for ephemeral tests)."""

    backend_name = "memory"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._records: dict[tuple[str, int], ChannelLedgerRecord] = {}

    def get(self, client: str, channel_id: int) -> ChannelLedgerRecord | None:
        key = (Web3.to_checksum_address(client), int(channel_id))
        with self._lock:
            return self._records.get(key)

    def upsert(self, record: ChannelLedgerRecord) -> None:
        key = record.key
        with self._lock:
            self._records[key] = ChannelLedgerRecord(
                latest_voucher=record.latest_voucher,
                cumulative_metered_wei=int(record.cumulative_metered_wei),
                last_settled_wei=int(record.last_settled_wei),
                token_address=record.token_address,
                updated_at=record.updated_at or int(time.time()),
            )

    def mark_settled(self, client: str, channel_id: int, settled_wei: int) -> None:
        key = (Web3.to_checksum_address(client), int(channel_id))
        with self._lock:
            rec = self._records.get(key)
            if rec is not None:
                rec.last_settled_wei = max(rec.last_settled_wei, int(settled_wei))
                rec.updated_at = int(time.time())

    def list_all(self) -> list[ChannelLedgerRecord]:
        with self._lock:
            return list(self._records.values())


_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS econ_channels (
    client                  TEXT NOT NULL,
    channel_id              TEXT NOT NULL,
    provider                TEXT NOT NULL,
    cumulative_authorized   TEXT NOT NULL,
    max_call_cost           TEXT NOT NULL,
    nonce                   INTEGER NOT NULL,
    expiry                  INTEGER NOT NULL,
    signature               TEXT NOT NULL,
    cumulative_metered_wei  TEXT NOT NULL,
    last_settled_wei        TEXT NOT NULL,
    token_address           TEXT NOT NULL DEFAULT '',
    updated_at              INTEGER NOT NULL,
    PRIMARY KEY (client, channel_id)
);
"""


def _row_to_record(row: tuple[Any, ...]) -> ChannelLedgerRecord:
    (
        client,
        channel_id,
        provider,
        cumulative_authorized,
        max_call_cost,
        nonce,
        expiry,
        signature,
        cumulative_metered_wei,
        last_settled_wei,
        token_address,
        updated_at,
    ) = row
    voucher = CumulativeVoucher(
        client=Web3.to_checksum_address(client),
        provider=Web3.to_checksum_address(provider),
        channel_id=int(channel_id),
        cumulative_authorized=int(cumulative_authorized),
        max_call_cost=int(max_call_cost),
        nonce=int(nonce),
        expiry=int(expiry),
        signature=str(signature),
    )
    return ChannelLedgerRecord(
        latest_voucher=voucher,
        cumulative_metered_wei=int(cumulative_metered_wei),
        last_settled_wei=int(last_settled_wei),
        token_address=str(token_address or ""),
        updated_at=int(updated_at),
    )


class SQLiteVoucherStore(VoucherStore):
    """Crash-safe SQLite WAL backend surviving sidecar container restarts."""

    backend_name = "sqlite"

    def __init__(self, db_path: str | Path) -> None:
        self._lock = threading.RLock()
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        with self._lock:
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL;")
                self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute(_SQLITE_SCHEMA)
            self._conn.commit()

    def get(self, client: str, channel_id: int) -> ChannelLedgerRecord | None:
        cs_client = Web3.to_checksum_address(client)
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT client, channel_id, provider, cumulative_authorized, max_call_cost,
                       nonce, expiry, signature, cumulative_metered_wei, last_settled_wei,
                       token_address, updated_at
                FROM econ_channels
                WHERE client = ? AND channel_id = ?
                """,
                (cs_client, str(int(channel_id))),
            )
            row = cur.fetchone()
        return _row_to_record(row) if row is not None else None

    def upsert(self, record: ChannelLedgerRecord) -> None:
        v = record.latest_voucher
        ts = record.updated_at or int(time.time())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO econ_channels (
                    client, channel_id, provider, cumulative_authorized, max_call_cost,
                    nonce, expiry, signature, cumulative_metered_wei, last_settled_wei,
                    token_address, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(client, channel_id) DO UPDATE SET
                    provider = excluded.provider,
                    cumulative_authorized = excluded.cumulative_authorized,
                    max_call_cost = excluded.max_call_cost,
                    nonce = excluded.nonce,
                    expiry = excluded.expiry,
                    signature = excluded.signature,
                    cumulative_metered_wei = excluded.cumulative_metered_wei,
                    last_settled_wei = excluded.last_settled_wei,
                    token_address = excluded.token_address,
                    updated_at = excluded.updated_at
                """,
                (
                    Web3.to_checksum_address(v.client),
                    str(int(v.channel_id)),
                    Web3.to_checksum_address(v.provider),
                    str(int(v.cumulative_authorized)),
                    str(int(v.max_call_cost)),
                    int(v.nonce),
                    int(v.expiry),
                    v.signature,
                    str(int(record.cumulative_metered_wei)),
                    str(int(record.last_settled_wei)),
                    record.token_address,
                    ts,
                ),
            )
            self._conn.commit()

    def mark_settled(self, client: str, channel_id: int, settled_wei: int) -> None:
        cs_client = Web3.to_checksum_address(client)
        ts = int(time.time())
        with self._lock:
            self._conn.execute(
                """
                UPDATE econ_channels
                SET last_settled_wei = ?, updated_at = ?
                WHERE client = ? AND channel_id = ?
                """,
                (str(int(settled_wei)), ts, cs_client, str(int(channel_id))),
            )
            self._conn.commit()

    def list_all(self) -> list[ChannelLedgerRecord]:
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT client, channel_id, provider, cumulative_authorized, max_call_cost,
                       nonce, expiry, signature, cumulative_metered_wei, last_settled_wei,
                       token_address, updated_at
                FROM econ_channels
                ORDER BY updated_at ASC
                """
            )
            rows = cur.fetchall()
        return [_row_to_record(row) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class PostgresVoucherStore(VoucherStore):
    """PostgreSQL backend for multi-replica Kubernetes deployments (requires psycopg or psycopg2)."""

    backend_name = "postgres"

    def __init__(self, dsn: str, connection: Any | None = None) -> None:
        self._lock = threading.RLock()
        self.dsn = dsn
        self._conn = connection if connection is not None else self._connect(dsn)
        with self._lock:
            with self._conn.cursor() as cur:
                cur.execute(_SQLITE_SCHEMA)
            self._conn.commit()

    @staticmethod
    def _connect(dsn: str) -> Any:
        try:
            import psycopg  # type: ignore[import-not-found]

            return psycopg.connect(dsn)
        except ImportError:
            pass
        try:
            import psycopg2  # type: ignore[import-not-found]

            return psycopg2.connect(dsn)
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL voucher storage requires 'psycopg[binary]' or 'psycopg2-binary'. "
                "Install with: pip install 'psycopg[binary]'"
            ) from exc

    def get(self, client: str, channel_id: int) -> ChannelLedgerRecord | None:
        cs_client = Web3.to_checksum_address(client)
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT client, channel_id, provider, cumulative_authorized, max_call_cost,
                       nonce, expiry, signature, cumulative_metered_wei, last_settled_wei,
                       token_address, updated_at
                FROM econ_channels
                WHERE client = %s AND channel_id = %s
                """,
                (cs_client, str(int(channel_id))),
            )
            row = cur.fetchone()
        return _row_to_record(row) if row is not None else None

    def upsert(self, record: ChannelLedgerRecord) -> None:
        v = record.latest_voucher
        ts = record.updated_at or int(time.time())
        with self._lock:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO econ_channels (
                        client, channel_id, provider, cumulative_authorized, max_call_cost,
                        nonce, expiry, signature, cumulative_metered_wei, last_settled_wei,
                        token_address, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (client, channel_id) DO UPDATE SET
                        provider = EXCLUDED.provider,
                        cumulative_authorized = EXCLUDED.cumulative_authorized,
                        max_call_cost = EXCLUDED.max_call_cost,
                        nonce = EXCLUDED.nonce,
                        expiry = EXCLUDED.expiry,
                        signature = EXCLUDED.signature,
                        cumulative_metered_wei = EXCLUDED.cumulative_metered_wei,
                        last_settled_wei = EXCLUDED.last_settled_wei,
                        token_address = EXCLUDED.token_address,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        Web3.to_checksum_address(v.client),
                        str(int(v.channel_id)),
                        Web3.to_checksum_address(v.provider),
                        str(int(v.cumulative_authorized)),
                        str(int(v.max_call_cost)),
                        int(v.nonce),
                        int(v.expiry),
                        v.signature,
                        str(int(record.cumulative_metered_wei)),
                        str(int(record.last_settled_wei)),
                        record.token_address,
                        ts,
                    ),
                )
            self._conn.commit()

    def mark_settled(self, client: str, channel_id: int, settled_wei: int) -> None:
        cs_client = Web3.to_checksum_address(client)
        ts = int(time.time())
        with self._lock:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE econ_channels
                    SET last_settled_wei = %s, updated_at = %s
                    WHERE client = %s AND channel_id = %s
                    """,
                    (str(int(settled_wei)), ts, cs_client, str(int(channel_id))),
                )
            self._conn.commit()

    def list_all(self) -> list[ChannelLedgerRecord]:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT client, channel_id, provider, cumulative_authorized, max_call_cost,
                       nonce, expiry, signature, cumulative_metered_wei, last_settled_wei,
                       token_address, updated_at
                FROM econ_channels
                ORDER BY updated_at ASC
                """
            )
            rows = cur.fetchall()
        return [_row_to_record(row) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def create_voucher_store(storage_url: str | None) -> VoucherStore:
    """Instantiate a VoucherStore from a DSN/URL string.

    Supported formats:
      - None / "" / "memory://"              -> InMemoryVoucherStore
      - "sqlite:///:memory:"                 -> SQLiteVoucherStore(":memory:")
      - "sqlite:///path/to/vouchers.db"      -> SQLiteVoucherStore("path/to/vouchers.db")
      - "sqlite:////abs/path/to/vouchers.db" -> SQLiteVoucherStore("/abs/path/to/vouchers.db")
      - "postgresql://..." / "postgres://..."-> PostgresVoucherStore(dsn)
    """
    if storage_url is None:
        return InMemoryVoucherStore()
    raw = storage_url.strip()
    if raw == "" or raw == "memory://":
        return InMemoryVoucherStore()
    if raw == "sqlite:///:memory:":
        return SQLiteVoucherStore(":memory:")
    if raw.startswith("sqlite:///"):
        return SQLiteVoucherStore(raw[len("sqlite:///") :])
    if raw.startswith("sqlite://"):
        return SQLiteVoucherStore(raw[len("sqlite://") :])
    if raw.startswith(("postgresql://", "postgres://")):
        return PostgresVoucherStore(raw)
    if raw.endswith((".db", ".sqlite", ".sqlite3")):
        return SQLiteVoucherStore(raw)
    raise ValueError(
        f"Unsupported AMORTIA_STORAGE_URL scheme: {storage_url!r}. "
        "Use memory://, sqlite:///path/to/vouchers.db, or postgresql://..."
    )
