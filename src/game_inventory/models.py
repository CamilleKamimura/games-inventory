# src/game_inventory/models.py
from dataclasses import dataclass


@dataclass(frozen=True)
class GameItem:
    store: str
    store_game_id: str
    title: str
    normalized_title: str
    redemption_platform: str | None = None