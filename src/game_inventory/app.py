from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st

from game_inventory.fuzzy_matcher import search_library, suggest_fuzzy_duplicates

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BASE_DIR / "data" / "inventory.db"


@st.cache_resource
def get_connection(db_path_str: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path_str, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def load_summary(conn: sqlite3.Connection) -> dict[str, int]:
    total_active = conn.execute(
        "SELECT COUNT(*) AS cnt FROM store_games WHERE is_active = 1;"
    ).fetchone()["cnt"]

    total_canonical = conn.execute(
        "SELECT COUNT(*) AS cnt FROM games;"
    ).fetchone()["cnt"]

    duplicates_count = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM (
            SELECT g.id
            FROM games g
            JOIN store_games sg ON sg.game_id = g.id
            WHERE sg.is_active = 1
            GROUP BY g.id
            HAVING COUNT(DISTINCT sg.store) > 1
        );
        """
    ).fetchone()["cnt"]

    return {
        "total_active": int(total_active),
        "total_canonical": int(total_canonical),
        "duplicates_count": int(duplicates_count),
    }


def load_duplicates(
    conn: sqlite3.Connection,
    selected_stores: list[str],
    search_term: str,
) -> pd.DataFrame:
    query = """
        SELECT
            g.canonical_title AS titulo_canônico,
            g.normalized_title AS chave_normalizada,
            COUNT(DISTINCT sg.store) AS qtd_lojas,
            GROUP_CONCAT(DISTINCT sg.store) AS lojas,
            GROUP_CONCAT(
                sg.store || ': ' || sg.raw_title ||
                CASE
                    WHEN sg.redemption_platform IS NOT NULL
                    THEN ' [' || sg.redemption_platform || ']'
                    ELSE ''
                END,
                ' | '
            ) AS detalhes_por_loja
        FROM games g
        JOIN store_games sg ON sg.game_id = g.id
        WHERE sg.is_active = 1
        GROUP BY g.id, g.canonical_title, g.normalized_title
        HAVING COUNT(DISTINCT sg.store) > 1
        ORDER BY qtd_lojas DESC, g.canonical_title ASC;
    """
    df = pd.read_sql_query(query, conn)

    if df.empty:
        return df

    if selected_stores:
        df = df[
            df["lojas"].apply(
                lambda lojas_str: any(store in lojas_str.split(",") for store in selected_stores)
            )
        ]

    if search_term.strip():
        term = search_term.strip().lower()
        df = df[
            df["titulo_canônico"].str.lower().str.contains(term, na=False)
            | df["detalhes_por_loja"].str.lower().str.contains(term, na=False)
        ]

    return df.reset_index(drop=True)


def load_recent_history(
    conn: sqlite3.Connection,
    event_filter: str,
    limit: int = 50,
) -> pd.DataFrame:
    base_query = """
        SELECT
            ih.recorded_at AS data_hora,
            ih.event_type AS evento,
            sg.store AS loja,
            sg.raw_title AS titulo,
            COALESCE(ih.old_value, '-') AS valor_anterior,
            COALESCE(ih.new_value, '-') AS novo_valor,
            sr.status AS status_sync
        FROM inventory_history ih
        JOIN store_games sg ON sg.id = ih.store_game_id
        JOIN sync_runs sr ON sr.id = ih.sync_run_id
    """
    params: list[object] = []

    if event_filter != "todos":
        base_query += " WHERE ih.event_type = ?"
        params.append(event_filter)

    base_query += " ORDER BY ih.recorded_at DESC, ih.id DESC LIMIT ?;"
    params.append(limit)

    return pd.read_sql_query(base_query, conn, params=params)


def main() -> None:
    st.set_page_config(
        page_title="Inventário Unificado de Jogos",
        layout="wide",
    )
    st.title("Inventário Unificado de Jogos")
    st.caption("Consulta de títulos duplicados entre lojas e histórico de sincronizações.")

    with st.sidebar:
        st.header("Configuração")
        db_input = st.text_input("Caminho do banco SQLite", value=str(DEFAULT_DB_PATH))
        if st.button("Atualizar dados"):
            st.cache_resource.clear()
            st.rerun()

    db_path = Path(db_input)
    if not db_path.exists():
        st.warning("Banco não encontrado. Execute `python -m game_inventory` para sincronizar os dados.")
        return

    conn = get_connection(str(db_path.resolve()))
    summary = load_summary(conn)

    col1, col2, col3 = st.columns(3)
    col1.metric("Jogos ativos (todas as lojas)", summary["total_active"])
    col2.metric("Títulos normalizados únicos", summary["total_canonical"])
    col3.metric("Duplicatas entre lojas", summary["duplicates_count"])

    st.divider()

    tab_check, tab_dup, tab_fuzzy, tab_hist = st.tabs(
        ["Antes de comprar", "Duplicatas entre lojas", "Possíveis correspondências", "Histórico recente"]
    )

    with tab_check:
        st.subheader("Verifique se você já possui o jogo")
        st.caption(
            "A busca considera as bibliotecas sincronizadas. Correspondências aproximadas são sugestões, não confirmações."
        )
        with st.form("library_purchase_check"):
            title_query = st.text_input(
                "Título do jogo",
                placeholder="Ex.: The Witcher 3, Hades, Cyberpunk 2077",
                key="purchase_title_query",
            )
            submitted = st.form_submit_button(
                "Verificar biblioteca",
                key="purchase_lookup_submit",
            )

        if submitted:
            if not title_query.strip():
                st.warning("Digite o título que você está pensando em comprar.")
            else:
                matches = search_library(conn, title_query)
                if not matches:
                    st.info(
                        "Não encontrei esse título nem uma correspondência próxima nas bibliotecas sincronizadas."
                    )
                else:
                    exact_matches = [match for match in matches if match.normalized_exact]
                    if exact_matches:
                        st.success("Encontrei um título equivalente na sua biblioteca.")
                        st.caption(
                            "A normalização pode agrupar algumas edições. Confira os títulos registrados antes de decidir."
                        )
                    else:
                        st.info(
                            "Não encontrei uma correspondência exata; estes títulos podem ser versões ou jogos parecidos."
                        )

                    df_matches = pd.DataFrame(
                        [
                            {
                                "Título no inventário": match.canonical_title,
                                "Lojas": match.stores,
                                "Títulos registrados nas lojas": match.store_details,
                                "Similaridade": match.score,
                                "Tipo": "Normalizada" if match.normalized_exact else "Possível",
                            }
                            for match in matches
                        ]
                    )
                    st.dataframe(
                        df_matches,
                        width="stretch",
                        hide_index=True,
                        alt="Jogos da biblioteca que correspondem ao título consultado",
                    )

    with tab_dup:
        st.subheader("Títulos presentes em mais de uma loja")
        col_f1, col_f2 = st.columns([2, 1])
        search_term = col_f1.text_input("Buscar por título", placeholder="Ex.: Witcher, Cyberpunk...")
        selected_stores = col_f2.multiselect(
            "Filtrar lojas envolvidas",
            options=["steam", "epic", "amazon"],
            default=[],
        )

        df_dup = load_duplicates(conn, selected_stores=selected_stores, search_term=search_term)
        if df_dup.empty:
            st.info("Nenhum jogo duplicado encontrado com os filtros atuais.")
        else:
            st.dataframe(df_dup, width="stretch", hide_index=True)

    with tab_fuzzy:
        st.subheader("Títulos semelhantes que podem representar o mesmo jogo")
        threshold = st.slider("Similaridade mínima", min_value=50.0, max_value=100.0, value=82.0, step=1.0)
        suggestions = suggest_fuzzy_duplicates(conn, threshold=threshold)
        if suggestions:
            df_suggestions = pd.DataFrame([
                {
                    "Título 1": s.source_title,
                    "Lojas 1": s.source_stores,
                    "Título 2": s.candidate_title,
                    "Lojas 2": s.candidate_stores,
                    "Similaridade": s.score,
                }
                for s in suggestions
            ])
            st.dataframe(df_suggestions, width="stretch", hide_index=True)
        else:
            st.info("Nenhuma correspondência aproximada encontrada.")

    with tab_hist:
        st.subheader("Últimas alterações registradas")
        col_h1, col_h2 = st.columns([1, 1])
        event_filter = col_h1.selectbox(
            "Tipo de evento",
            options=["todos", "added", "reactivated", "deactivated", "title_changed"],
        )
        limit = col_h2.slider("Quantidade de registros", min_value=10, max_value=200, value=50, step=10)

        df_hist = load_recent_history(conn, event_filter=event_filter, limit=limit)
        if df_hist.empty:
            st.info("Nenhum evento encontrado no histórico.")
        else:
            st.dataframe(df_hist, width="stretch", hide_index=True)


if __name__ == "__main__":
    main()