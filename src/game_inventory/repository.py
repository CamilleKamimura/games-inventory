# src/game_inventory/repository.py
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class SyncGameInput:
    store: str
    store_game_id: str
    raw_title: str
    normalized_title: str
    redemption_platform: str | None = None


class InventoryRepository:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_schema(self, schema_sql: str) -> None:
        with self._connect() as conn:
            conn.executescript(schema_sql)

    def _get_or_create_canonical_game(
        self,
        conn: sqlite3.Connection,
        raw_title: str,
        normalized_title: str,
    ) -> int:
        row = conn.execute(
            "SELECT id FROM games WHERE normalized_title = ?;",
            (normalized_title,),
        ).fetchone()

        if row is not None:
            conn.execute(
                "UPDATE games SET updated_at = datetime('now') WHERE id = ?;",
                (row["id"],),
            )
            return int(row["id"])

        cursor = conn.execute(
            """
            INSERT INTO games (canonical_title, normalized_title)
            VALUES (?, ?);
            """,
            (raw_title, normalized_title),
        )
        assert cursor.lastrowid is not None
        return int(cursor.lastrowid)

    def _upsert_single_store_game(
        self,
        conn: sqlite3.Connection,
        sync_run_id: int,
        item: SyncGameInput,
    ) -> int:
        game_id = self._get_or_create_canonical_game(
            conn=conn,
            raw_title=item.raw_title,
            normalized_title=item.normalized_title,
        )

        existing = conn.execute(
            """
            SELECT id, raw_title, is_active
            FROM store_games
            WHERE store = ? AND store_game_id = ?;
            """,
            (item.store, item.store_game_id),
        ).fetchone()

        if existing is None:
            cursor = conn.execute(
                """
                INSERT INTO store_games (
                    game_id, store, store_game_id, raw_title,
                    redemption_platform, is_active, first_seen_at, last_seen_at
                )
                VALUES (?, ?, ?, ?, ?, 1, datetime('now'), datetime('now'));
                """,
                (
                    game_id,
                    item.store,
                    item.store_game_id,
                    item.raw_title,
                    item.redemption_platform,
                ),
            )
            store_game_pk = int(cursor.lastrowid)

            conn.execute(
                """
                INSERT INTO inventory_history (
                    sync_run_id, store_game_id, event_type, old_value, new_value
                )
                VALUES (?, ?, 'added', NULL, ?);
                """,
                (sync_run_id, store_game_pk, item.raw_title),
            )
            return store_game_pk

        store_game_pk = int(existing["id"])
        old_title = str(existing["raw_title"])
        was_active = int(existing["is_active"]) == 1

        if not was_active:
            conn.execute(
                """
                INSERT INTO inventory_history (
                    sync_run_id, store_game_id, event_type, old_value, new_value
                )
                VALUES (?, ?, 'reactivated', '0', '1');
                """,
                (sync_run_id, store_game_pk),
            )

        if old_title != item.raw_title:
            conn.execute(
                """
                INSERT INTO inventory_history (
                    sync_run_id, store_game_id, event_type, old_value, new_value
                )
                VALUES (?, ?, 'title_changed', ?, ?);
                """,
                (sync_run_id, store_game_pk, old_title, item.raw_title),
            )

        conn.execute(
            """
            UPDATE store_games
            SET game_id = ?,
                raw_title = ?,
                redemption_platform = COALESCE(?, redemption_platform),
                is_active = 1,
                last_seen_at = datetime('now')
            WHERE id = ?;
            """,
            (
                game_id,
                item.raw_title,
                item.redemption_platform,
                store_game_pk,
            ),
        )
        return store_game_pk

    def sync_store_inventory(
        self,
        store: str,
        items: Sequence[SyncGameInput],
        deactivate_missing: bool = True,
    ) -> int:
        """
        Sincroniza o inventário completo de uma loja em uma transação atômica.
        Retorna o ID da execução em sync_runs.
        """
        with self._connect() as conn:
            run_cursor = conn.execute(
                "INSERT INTO sync_runs (status, notes) VALUES ('running', ?);",
                (f"Sincronização da loja: {store}",),
            )
            sync_run_id = int(run_cursor.lastrowid)

            try:
                seen_store_ids: set[str] = set()

                for item in items:
                    if item.store != store:
                        raise ValueError(
                            f"Item com loja '{item.store}' enviado na sincronização de '{store}'."
                        )
                    self._upsert_single_store_game(conn, sync_run_id, item)
                    seen_store_ids.add(item.store_game_id)

                if deactivate_missing:
                    active_rows = conn.execute(
                        """
                        SELECT id, store_game_id, raw_title
                        FROM store_games
                        WHERE store = ? AND is_active = 1;
                        """,
                        (store,),
                    ).fetchall()

                    for row in active_rows:
                        if row["store_game_id"] not in seen_store_ids:
                            conn.execute(
                                """
                                UPDATE store_games
                                SET is_active = 0
                                WHERE id = ?;
                                """,
                                (row["id"],),
                            )
                            conn.execute(
                                """
                                INSERT INTO inventory_history (
                                    sync_run_id, store_game_id, event_type, old_value, new_value
                                )
                                VALUES (?, ?, 'deactivated', ?, NULL);
                                """,
                                (sync_run_id, row["id"], row["raw_title"]),
                            )

                conn.execute(
                    """
                    UPDATE sync_runs
                    SET finished_at = datetime('now'),
                        status = 'success'
                    WHERE id = ?;
                    """,
                    (sync_run_id,),
                )
                return sync_run_id

            except Exception as exc:
                conn.execute(
                    """
                    UPDATE sync_runs
                    SET finished_at = datetime('now'),
                        status = 'failed',
                        notes = ?
                    WHERE id = ?;
                    """,
                    (f"Erro na loja {store}: {exc}", sync_run_id),
                )
                raise