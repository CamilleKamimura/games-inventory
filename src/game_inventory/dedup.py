# src/game_inventory/dedup.py
from collections import defaultdict
import re
import unicodedata

from .models import GameItem

EDITION_SUFFIXES = [
    r"\bgame of the year( edition)?\b",
    r"\bgoty( edition)?\b",
    r"\bdefinitive edition\b",
    r"\bcomplete edition\b",
    r"\bgold edition\b",
    r"\bdeluxe edition\b",
    r"\bultimate edition\b",
    r"\bremastered\b",
]


def normalize_title(title: str) -> str:
    text = unicodedata.normalize("NFKD", title)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    text = re.sub(r"[™®©]", "", text)

    for pattern in EDITION_SUFFIXES:
        text = re.sub(pattern, " ", text)

    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def find_duplicates(items: list[GameItem]) -> dict[str, list[GameItem]]:
    grouped: dict[str, list[GameItem]] = defaultdict(list)
    for item in items:
        grouped[item.normalized_title].append(item)

    # Considera duplicata apenas quando aparece em mais de uma loja (ou mais de uma entrada)
    return {
        norm_title: entries
        for norm_title, entries in grouped.items()
        if len({e.store for e in entries}) > 1 or len(entries) > 1
    }