# src/game_inventory/collectors.py
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import requests

from .dedup import normalize_title
from .models import GameItem


def _write_json_atomically(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as output_file:
            json.dump(payload, output_file, ensure_ascii=False, indent=2)
            output_file.write("\n")
        os.replace(temporary_path, path)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _load_gog_title_cache(path: Path) -> tuple[dict[str, str], list[dict[str, str]]]:
    if not path.exists():
        return {}, []

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Não foi possível ler o cache local de jogos GOG.") from exc

    if isinstance(payload, list):
        games = payload
        cached_titles: dict[str, str] = {}
    elif isinstance(payload, dict):
        games = payload.get("games", [])
        cached_titles = {
            str(game_id): str(title).strip()
            for game_id, title in payload.get("cache", {}).items()
            if str(game_id).strip() and str(title).strip()
        } if isinstance(payload.get("cache", {}), dict) else {}
    else:
        raise RuntimeError("O cache local de jogos GOG tem um formato inválido.")

    active_games: list[dict[str, str]] = []
    if isinstance(games, list):
        for game in games:
            if not isinstance(game, dict):
                continue
            game_id = str(game.get("id", "")).strip()
            title = str(game.get("title", "")).strip()
            if game_id and title:
                cached_titles.setdefault(game_id, title)
                active_games.append({"id": game_id, "title": title})

    return cached_titles, active_games


def refresh_gog_library_cache(
    galaxy_db_path: Path,
    ids_cache_path: Path,
    games_cache_path: Path,
) -> int:
    """Export owned GOG product IDs and resolve missing titles into a local cache."""
    if not galaxy_db_path.is_file():
        raise FileNotFoundError("Banco local do GOG Galaxy não encontrado.")

    with tempfile.TemporaryDirectory(prefix="games-inventory-gog-") as temporary_dir:
        snapshot_path = Path(temporary_dir) / "galaxy-snapshot.db"
        source_uri = f"{galaxy_db_path.resolve().as_uri()}?mode=ro"
        source_connection = sqlite3.connect(source_uri, uri=True, timeout=10)
        try:
            snapshot_connection = sqlite3.connect(snapshot_path)
            try:
                source_connection.backup(snapshot_connection)
            finally:
                snapshot_connection.close()
        finally:
            source_connection.close()

        snapshot_connection = sqlite3.connect(
            f"{snapshot_path.resolve().as_uri()}?mode=ro",
            uri=True,
        )
        try:
            rows = snapshot_connection.execute(
                """
                                SELECT DISTINCT p.id, p.name, gp.value
                FROM LibraryReleases l
                JOIN LicensedReleases x ON x.libraryId = l.id
                JOIN ReleaseProperties r ON r.releaseKey = l.releaseKey
                JOIN ProductsToReleaseKeys m ON m.releaseKey = r.releaseKey
                JOIN Products p ON p.id = m.gogId
                                LEFT JOIN GamePieces gp
                    ON gp.releaseKey = l.releaseKey
                    AND gp.userId = l.userId
                    AND gp.gamePieceTypeId = (
                        SELECT id FROM GamePieceTypes WHERE type = 'title'
                    )
                WHERE x.isOwned = 1
                  AND COALESCE(r.isVisibleInLibrary, 1) = 1
                  AND COALESCE(r.isDlc, 0) = 0
                  AND p.id IS NOT NULL
                ORDER BY p.id;
                """
            ).fetchall()
        finally:
            snapshot_connection.close()

    game_ids: list[str] = []
    local_titles: dict[str, str] = {}
    for product_id, product_name, title_piece in rows:
        if product_id is None:
            continue
        game_id = str(product_id)
        game_ids.append(game_id)

        title = str(product_name or "").strip()
        if title_piece:
            try:
                piece_data = json.loads(title_piece)
            except (TypeError, json.JSONDecodeError):
                piece_data = None
            if isinstance(piece_data, dict):
                title = str(piece_data.get("title") or title).strip()
            elif isinstance(piece_data, str):
                title = piece_data.strip() or title
        if title:
            local_titles[game_id] = title

    game_ids = sorted(set(game_ids))
    if not game_ids:
        raise RuntimeError("Nenhum jogo GOG compatível foi encontrado no banco local.")

    _write_json_atomically(ids_cache_path, {"ids": game_ids})
    cached_titles, previous_active_games = _load_gog_title_cache(games_cache_path)
    cached_titles.update(local_titles)
    session = requests.Session()
    session.headers.update({"User-Agent": "games-inventory/0.1"})

    for game_id in game_ids:
        if game_id in cached_titles:
            continue

        try:
            response = session.get(f"https://api.gog.com/products/{game_id}", timeout=20)
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Falha ao consultar um produto GOG ({type(exc).__name__}); cache parcial preservado."
            ) from None

        if response.status_code >= 400:
            raise RuntimeError(
                f"A API pública GOG respondeu com HTTP {response.status_code}; cache parcial preservado."
            )
        try:
            product = response.json()
        except ValueError:
            raise RuntimeError("A API pública GOG retornou JSON inválido.") from None

        title = str(product.get("title", "")).strip() if isinstance(product, dict) else ""
        if not title:
            raise RuntimeError("A API pública GOG não retornou o título de um produto.")

        cached_titles[game_id] = title
        _write_json_atomically(
            games_cache_path,
            {"games": previous_active_games, "cache": cached_titles},
        )

    active_games = [
        {
            "id": game_id,
            "title": cached_titles[game_id],
            "redemption_platform": "GOG",
        }
        for game_id in game_ids
    ]
    _write_json_atomically(
        games_cache_path,
        {"games": active_games, "cache": cached_titles},
    )
    return len(active_games)


def _find_cli(environment_variable: str, default_name: str) -> str | None:
    configured_name = os.getenv(environment_variable, default_name)
    return shutil.which(configured_name)


def _run_cli(command: list[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        capture_output=True,
        check=False,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or f"processo terminou com código {result.returncode}"
        raise RuntimeError(detail)
    return result


def _run_cli_json(command: list[str]) -> object:
    result = _run_cli(command)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("o CLI não retornou JSON válido") from exc


def fetch_legendary_games() -> list[GameItem] | None:
    executable = _find_cli("LEGENDARY_CLI", "legendary")
    if executable is None:
        return None

    payload = _run_cli_json([executable, "list", "--json"])
    if not isinstance(payload, list):
        raise RuntimeError("a resposta JSON do Legendary não é uma lista")

    items: list[GameItem] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        title = str(row.get("app_title") or "").strip()
        game_id = str(row.get("app_name") or "").strip()
        if title and game_id:
            items.append(
                GameItem(
                    store="epic",
                    store_game_id=game_id,
                    title=title,
                    normalized_title=normalize_title(title),
                    redemption_platform="Epic Games",
                )
            )
    return items


def fetch_nile_games() -> list[GameItem] | None:
    executable = _find_cli("NILE_CLI", "nile")
    if executable is None:
        return None

    _run_cli([executable, "library", "sync"])
    payload = _run_cli_json([executable, "library", "list", "--json"])
    if not isinstance(payload, list):
        raise RuntimeError("a resposta JSON do Nile não é uma lista")

    items: list[GameItem] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        product = row.get("product")
        if not isinstance(product, dict):
            continue
        title = str(product.get("title") or "").strip()
        game_id = str(product.get("id") or "").strip()
        if title and game_id:
            items.append(
                GameItem(
                    store="amazon",
                    store_game_id=game_id,
                    title=title,
                    normalized_title=normalize_title(title),
                    redemption_platform="Amazon Games",
                )
            )
    return items


def _steam_api_get_json(url: str, params: dict[str, object]) -> dict[str, object]:
    try:
        response = requests.get(url, params=params, timeout=30)
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Falha de comunicação com a API Steam ({type(exc).__name__})."
        ) from None

    if response.status_code >= 400:
        raise RuntimeError(f"A API Steam respondeu com HTTP {response.status_code}.")

    try:
        payload = response.json()
    except ValueError:
        raise RuntimeError("A API Steam retornou uma resposta JSON inválida.") from None

    if not isinstance(payload, dict):
        raise RuntimeError("A API Steam retornou uma resposta inesperada.")
    return payload


def _resolve_steam_id(api_key: str, steam_id: str) -> str:
    if steam_id.isdecimal():
        return steam_id

    payload = _steam_api_get_json(
        "https://api.steampowered.com/ISteamUser/ResolveVanityURL/v1/",
        {"key": api_key, "vanityurl": steam_id},
    )
    result = payload.get("response")
    if not isinstance(result, dict) or result.get("success") != 1:
        raise RuntimeError(
            "Não foi possível resolver STEAM_ID. Use o nome personalizado válido ou SteamID64."
        )

    resolved_id = result.get("steamid")
    if not isinstance(resolved_id, str) or not resolved_id.isdecimal():
        raise RuntimeError("A Steam não retornou um SteamID64 válido.")
    return resolved_id


def fetch_steam_games(api_key: str, steam_id: str) -> list[GameItem]:
    resolved_steam_id = _resolve_steam_id(api_key, steam_id.strip())
    payload = _steam_api_get_json(
        "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/",
        {
            "key": api_key,
            "steamid": resolved_steam_id,
            "include_appinfo": 1,
            "include_played_free_games": 1,
        },
    )
    steam_response = payload.get("response")
    if not isinstance(steam_response, dict):
        raise RuntimeError("A Steam API não retornou os dados da biblioteca.")
    games_raw = steam_response.get("games", [])
    items: list[GameItem] = []

    for g in games_raw:
        name = (g.get("name") or "").strip()
        app_id = str(g.get("appid", ""))
        if name and app_id:
            items.append(
                GameItem(
                    store="steam",
                    store_game_id=app_id,
                    title=name,
                    normalized_title=normalize_title(name),
                    redemption_platform="Steam",
                )
            )
    return items


def load_json_library(path: Path, store: str, id_key: str, title_key: str) -> list[GameItem]:
    """Lê um arquivo JSON exportado/estruturado com lista de jogos da loja."""
    if not path.exists():
        return []

    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data if isinstance(data, list) else data.get("games", [])
    items: list[GameItem] = []

    for row in entries:
        title = str(row.get(title_key, "")).strip()
        game_id = str(row.get(id_key, "")).strip()
        redemption_platform = str(row.get("redemption_platform", "")).strip() or None
        if title and game_id:
            items.append(
                GameItem(
                    store=store,
                    store_game_id=game_id,
                    title=title,
                    normalized_title=normalize_title(title),
                    redemption_platform=redemption_platform,
                )
            )
    return items