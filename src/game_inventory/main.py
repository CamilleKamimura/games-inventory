# src/game_inventory/main.py
import os
from pathlib import Path

from dotenv import load_dotenv

from .collectors import (
    fetch_legendary_games,
    fetch_nile_games,
    fetch_steam_games,
    load_json_library,
    refresh_gog_library_cache,
)
from .models import GameItem
from .repository import InventoryRepository, SyncGameInput

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BASE_DIR / "data" / "inventory.db"
SCHEMA_PATH = BASE_DIR / "data" / "schema.sql"


def _to_sync_input(item: GameItem) -> SyncGameInput:
    return SyncGameInput(
        store=item.store,
        store_game_id=item.store_game_id,
        raw_title=item.title,
        normalized_title=item.normalized_title,
        redemption_platform=item.redemption_platform,
    )


def run() -> None:
    load_dotenv(BASE_DIR / ".env")

    repository = InventoryRepository(DEFAULT_DB_PATH)
    repository.db_path.parent.mkdir(parents=True, exist_ok=True)
    repository.init_schema(SCHEMA_PATH.read_text(encoding="utf-8"))

    collectors: list[tuple[str, list[GameItem]]] = []

    steam_key = os.getenv("STEAM_API_KEY", "").strip()
    steam_id = os.getenv("STEAM_ID", "").strip()
    if steam_key and steam_id:
        try:
            steam_games = fetch_steam_games(steam_key, steam_id)
            collectors.append(("steam", steam_games))
            print(f"Steam: {len(steam_games)} jogos encontrados")
        except Exception as exc:
            print(f"Steam: falha na coleta ({exc})")
    else:
        print("Steam: variáveis STEAM_API_KEY e STEAM_ID não configuradas; sincronização omitida")

    for store, label, collector in (
        ("epic", "Epic", fetch_legendary_games),
        ("amazon", "Amazon Prime Gaming", fetch_nile_games),
    ):
        try:
            games = collector()
        except Exception as exc:
            print(f"{label}: falha na coleta; loja ignorada ({exc})")
            continue

        if games is None:
            print(f"{label}: CLI não encontrado; loja ignorada")
            continue

        collectors.append((store, games))
        print(f"{label}: {len(games)} jogos encontrados")

    gog_db_path = Path(
        os.getenv(
            "GOG_GALAXY_DB",
            str(
                Path(os.getenv("PROGRAMDATA", "C:/ProgramData"))
                / "GOG.com"
                / "Galaxy"
                / "storage"
                / "galaxy-2.0.db"
            ),
        )
    ).expanduser()
    gog_ids_path = BASE_DIR / "data" / "gog_ids.json"
    gog_games_path = BASE_DIR / "data" / "gog_games.json"
    try:
        resolved_count = refresh_gog_library_cache(
            galaxy_db_path=gog_db_path,
            ids_cache_path=gog_ids_path,
            games_cache_path=gog_games_path,
        )
        gog_games = load_json_library(
            path=gog_games_path,
            store="gog",
            id_key="id",
            title_key="title",
        )
        if len(gog_games) != resolved_count:
            raise RuntimeError("o cache GOG não contém todos os títulos resolvidos")
        collectors.append(("gog", gog_games))
        print(f"GOG: {len(gog_games)} jogos encontrados")
    except Exception as exc:
        print(f"GOG: falha na coleta; loja ignorada ({exc})")

    total = 0
    for store, items in collectors:
        sync_items = [_to_sync_input(item) for item in items]
        run_id = repository.sync_store_inventory(store, sync_items)
        total += len(sync_items)
        print(f"- {store}: sincronização #{run_id} concluída")

    print(f"Total enviado: {total} registros")
    print(f"Banco atualizado: {DEFAULT_DB_PATH}")


if __name__ == "__main__":
    run()