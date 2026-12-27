from dataclasses import dataclass
import sqlite3
from rapidfuzz import fuzz, process

from .dedup import normalize_title


@dataclass(frozen=True)
class LibraryMatch:
    canonical_title: str
    stores: str
    store_details: str
    score: float
    normalized_exact: bool


@dataclass(frozen=True)
class FuzzySuggestion:
    source_title: str
    source_stores: str
    candidate_title: str
    candidate_stores: str
    score: float


def search_library(
    conn: sqlite3.Connection,
    title: str,
    threshold: float = 75.0,
    max_results: int = 5,
) -> list[LibraryMatch]:
    normalized_query = normalize_title(title)
    if not normalized_query:
        return []

    rows = conn.execute(
        """
        SELECT
            g.id,
            g.canonical_title,
            g.normalized_title,
            GROUP_CONCAT(DISTINCT sg.store) AS stores,
            GROUP_CONCAT(
                DISTINCT sg.store || ': ' || sg.raw_title ||
                CASE
                    WHEN sg.redemption_platform IS NOT NULL
                    THEN ' (' || sg.redemption_platform || ')'
                    ELSE ''
                END
            ) AS store_details
        FROM games g
        JOIN store_games sg ON sg.game_id = g.id
        WHERE sg.is_active = 1
        GROUP BY g.id, g.canonical_title, g.normalized_title
        ORDER BY g.canonical_title COLLATE NOCASE ASC;
        """
    ).fetchall()
    games = [
        {
            "canonical_title": str(row["canonical_title"]),
            "normalized_title": str(row["normalized_title"]),
            "stores": str(row["stores"] or ""),
            "store_details": str(row["store_details"] or ""),
        }
        for row in rows
    ]
    if not games:
        return []

    exact_matches = [
        game for game in games if game["normalized_title"] == normalized_query
    ]
    if exact_matches:
        return [
            LibraryMatch(
                canonical_title=game["canonical_title"],
                stores=game["stores"],
                store_details=game["store_details"],
                score=100.0,
                normalized_exact=True,
            )
            for game in exact_matches[:max_results]
        ]

    matches = process.extract(
        normalized_query,
        [game["normalized_title"] for game in games],
        scorer=fuzz.WRatio,
        score_cutoff=threshold,
        limit=max_results,
    )
    return [
        LibraryMatch(
            canonical_title=games[index]["canonical_title"],
            stores=games[index]["stores"],
            store_details=games[index]["store_details"],
            score=round(float(score), 1),
            normalized_exact=False,
        )
        for _, score, index in matches
    ]


def _load_active_canonical_games(conn: sqlite3.Connection) -> list[dict[str, str]]:
    rows = conn.execute(
        """
        SELECT
            g.id,
            g.canonical_title,
            g.normalized_title,
            GROUP_CONCAT(DISTINCT sg.store) AS stores
        FROM games g
        JOIN store_games sg ON sg.game_id = g.id
        WHERE sg.is_active = 1
        GROUP BY g.id, g.canonical_title, g.normalized_title
        ORDER BY g.normalized_title ASC;
        """
    ).fetchall()

    return [
        {
            "id": str(r["id"]),
            "canonical_title": str(r["canonical_title"]),
            "normalized_title": str(r["normalized_title"]),
            "stores": str(r["stores"] or ""),
        }
        for r in rows
    ]


def suggest_fuzzy_duplicates(
    conn: sqlite3.Connection,
    threshold: float = 82.0,
    only_different_stores: bool = True,
    max_suggestions: int = 100,
) -> list[FuzzySuggestion]:
    """
    Sugere pares de títulos normalizados parecidos, mas distintos entre si.
    """
    games = _load_active_canonical_games(conn)
    if len(games) < 2:
        return []

    norm_titles = [g["normalized_title"] for g in games]
    seen_pairs: set[tuple[str, str]] = set()
    suggestions: list[FuzzySuggestion] = []

    for idx, source in enumerate(games):
        source_norm = source["normalized_title"]
        source_stores_set = {s for s in source["stores"].split(",") if s}

        matches = process.extract(
            source_norm,
            norm_titles,
            scorer=fuzz.token_sort_ratio,
            score_cutoff=threshold,
            limit=10,
        )

        for _, score, cand_idx in matches:
            if cand_idx == idx:
                continue

            candidate = games[cand_idx]
            cand_norm = candidate["normalized_title"]

            # Já seria duplicata exata pelo mesmo normalized_title
            if source_norm == cand_norm:
                continue

            if only_different_stores:
                cand_stores_set = {s for s in candidate["stores"].split(",") if s}
                # Evita sugerir pares que já compartilham exatamente as mesmas lojas
                if source_stores_set == cand_stores_set:
                    continue

            pair_key = tuple(sorted((source_norm, cand_norm)))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            suggestions.append(
                FuzzySuggestion(
                    source_title=source["canonical_title"],
                    source_stores=source["stores"],
                    candidate_title=candidate["canonical_title"],
                    candidate_stores=candidate["stores"],
                    score=round(float(score), 1),
                )
            )

    suggestions.sort(key=lambda s: s.score, reverse=True)
    return suggestions[:max_suggestions]