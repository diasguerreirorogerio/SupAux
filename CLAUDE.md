# SupAux — guia para quem trabalha no código

Assistente de suporte técnico que fica na bandeja do Windows (Python + PyQt6 + LangChain). Funciona com IA
(OpenAI ou servidor compatível) e também **offline**. O README explica o produto; este arquivo explica como
mexer nele sem quebrar nada. Idioma do projeto: **português** (código, mensagens, commits, docs).

## Mapa do código

| Pasta | O que tem |
|---|---|
| `core/` | agente (`agent.py`: comandos `/...`, roteamento, dicas), banco do SupAux (`appdb.py`), relatórios, histórico, lembretes, notas, equipe |
| `gui/` | janela do chat, bandeja, Configurações (PyQt6) |
| `tools/` | acesso **somente leitura** ao banco do cliente, e-mail, consultas salvas |
| `rag/` | base de conhecimento (busca híbrida, glossário, importação de páginas) |
| `servidor_licencas/`, `site/` | servidor de licenças (FastAPI) e o site |
| `tests/` | ~1100 testes (`test_roundNN.py` antigos, `test_vNNN.py` por versão) |
| `docs/` | `manual/index.html`, `BANCO_DE_DADOS.md` |

## Rodar os testes

```bash
pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen python -m pytest tests -q
python -m pyflakes main.py core gui tools rag tests scripts   # o CI falha com import sobrando
```

Os testes de banco precisam de um PostgreSQL real e **são pulados** sem estas variáveis (o CI as define):
`SUPAUX_TEST_PG_HOST`, `SUPAUX_TEST_PG_PORT`, `SUPAUX_TEST_PG_DB` (`suporte`), `SUPAUX_TEST_PG_READONLY_USER`
(`leitor`), `SUPAUX_TEST_PG_ADMIN_USER` (`postgres`); a senha vem de `PG_PASSWORD`. O esquema de teste está em
`tests/sql/setup_test_db.sql`; cada teste do banco do SupAux cria e apaga um schema próprio (fixtures
`app_db`, `current_db`, `dead_db` em `tests/conftest.py`).

CI (`.github/workflows/ci.yml`): pyflakes + Ubuntu (3.11 e 3.12, PostgreSQL 16) + Windows + imagem Docker do
servidor de licenças. O Windows leva ~5 min. Pode rodar à mão na branch (`workflow_dispatch`).

## Ao entregar uma versão

1. `APP_VERSION` em `core/config.py` e uma seção nova no topo do `CHANGELOG.md` (em português, do ponto de
   vista de quem usa).
2. Comando novo: registrar em `core/help.py`, na tabela do `docs/manual/index.html` **e** no `README.md`
   — `tests/test_round21.py` falha se faltar em algum.
3. Teste novo em `tests/` (um arquivo `test_vNNN.py` por versão). Rodar a suíte inteira e o pyflakes antes do push.
4. Um PR por versão, squash merge, com o CI verde.

## Regras de arquitetura (não quebrar)

- **Dois bancos diferentes.** O banco do **cliente** (`tools/database_tools.py`) é só leitura: só `SELECT`,
  validado com sqlglot, é o único que a IA e o `/sql` enxergam. O banco do **SupAux** (`core/appdb.py`,
  PostgreSQL com escrita, schema próprio) guarda conversas, lembretes, notas etc. e **nunca** pode ser
  alcançado pela IA nem pelo `/sql`/`/rodar`.
- **Migrações do banco do SupAux** são numeradas em `appdb.MIGRATIONS`. Nunca edite uma já publicada:
  acrescente a próxima.
- **Cada módulo de dados tem plano B em arquivo** (`data/`): se o banco estiver fora, grava em arquivo e
  importa depois (`core/storage.py`). Quem recebe um caminho explícito usa arquivo (os testes dependem disso);
  só o caminho padrão usa o banco em uso (`appdb.backend(path, DEFAULT)`).
- **O banco abre no primeiro uso, no worker** (`HybridAgent._open_appdb`), nunca no construtor: a janela
  não pode esperar um servidor lento.
- **Privacidade (LGPD).** O conteúdo das conversas de um analista nunca aparece para colegas; só contagens
  e tempos (painel da equipe). Notas de clientes são compartilhadas, com o nome de quem anotou.
- Documentos (base de conhecimento, modelos, roteiros, consultas `.sql`, gravações) continuam em arquivos.

## Armadilhas já encontradas

- **PyQt6 está travado em 6.12.0** (`requirements.txt`): o runtime 6.12.1 dá *core dump* no modo offscreen.
  Só destrave testando o `test_round43` no CI.
- **Auto-update no Windows** (`core/updater.py`, script PowerShell): usar `ZipFile.ExtractToDirectory` com
  2 argumentos. `Expand-Archive -Force` quebra no PowerShell 5.1, o padrão do Windows.
- **`.env` nunca vai para git, backup ou relatório.** Senhas só por variável de ambiente
  (`PG_PASSWORD`, `SUPAUX_APP_DB_PASSWORD`, `OPENAI_API_KEY`...).
- Ao editar com heredoc em Python, cuidado com `open(p, "w")` seguido de leitura do mesmo arquivo: já
  truncou um arquivo para 0 bytes (restaurar com `git checkout -- arquivo`).
- A branch de trabalho (`claude/...`) acumula commits antigos já squashados no `main`: para empurrar sem
  force-push, `git merge -s ours origin/<branch>` e `git push`.

## GitHub

Use `gh api` (REST); o `gh pr`/GraphQL não funciona nas sessões na nuvem. CI: `gh api
repos/{owner}/{repo}/commits/{sha}/check-runs`. Nunca force-push, nunca edite o histórico do `main`.
