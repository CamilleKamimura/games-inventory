# Games Inventory

Inventário unificado de jogos coletados da Steam, Epic Games, Amazon Prime Gaming e GOG.
Os registros são armazenados no SQLite e podem ser consultados em um painel Streamlit.

## Instalação

Instale o `uv` seguindo a [documentação oficial](https://docs.astral.sh/uv/getting-started/installation/). Depois, execute o script correspondente ao seu sistema:

Linux:

```bash
bash scripts/setup-linux.sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
```

Os scripts instalam o Python 3.15 pelo `uv` e sincronizam as dependências conforme o `uv.lock`. Eles não criam nem alteram o `.env`, não autenticam nas lojas e não iniciam a sincronização dos jogos.

## Configuração das lojas

Instale os CLIs separadamente e faça login neles. O inventário não recebe nem armazena as credenciais das lojas.

- Epic Games: instale o [Legendary](https://github.com/legendary-gl/legendary/releases) e execute `legendary auth`.
- Amazon Prime Gaming: instale o [Nile](https://github.com/imLinguin/nile/releases) e execute `nile auth --login`.

Confirme que os comandos `legendary` e `nile` estão disponíveis no `PATH`. O Nile atualiza a biblioteca automaticamente durante a sincronização; para conferir manualmente, use `nile library sync` e `nile library list --json`. O Legendary pode ser conferido com `legendary list --json`.

Se os executáveis tiverem outros nomes ou caminhos, configure `LEGENDARY_CLI` e `NILE_CLI` no `.env`.

Se um CLI estiver ausente ou não autenticado, essa loja será ignorada; as outras fontes ainda poderão sincronizar.

Para GOG, mantenha o Galaxy instalado e conectado à sua conta. O inventário lê um snapshot do banco local, extrai IDs licenciados e tenta obter os títulos dos `GamePieces` locais; consulta a API pública de produtos GOG apenas para IDs sem título, guardando os resultados em cache. Por padrão, o banco fica em `%ProgramData%\GOG.com\Galaxy\storage\galaxy-2.0.db`; use `GOG_GALAXY_DB` no `.env` para informar outro caminho. Os arquivos `data/gog_ids.json` e `data/gog_games.json` são caches locais e não devem ser versionados.

## Configuração da Steam

Preencha `.env` ou configure variáveis do ambiente:

```text
STEAM_API_KEY=sua-chave
STEAM_ID=seu-steam-id-64
```

A Steam é opcional até você adicionar sua chave e seu Steam ID. Epic, Amazon Prime Gaming e GOG são coletadas pelos métodos descritos acima.

## Uso

Sincronizar as plataformas configuradas. Na primeira execução, isso também cria o banco de dados local:

```powershell
uv run python -m game_inventory
```

Depois, abra o painel:

```powershell
uv run streamlit run src/game_inventory/app.py
```

