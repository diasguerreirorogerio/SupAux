# SupAux — Agente de Suporte Técnico (Desktop / System Tray)

Aplicação desktop leve em PyQt6 que roda em segundo plano na bandeja do sistema
e abre um chat com um agente de IA de suporte técnico.

## Status

- [x] **Fase 1 — Interface:** bandeja, menu de contexto, chat, configurações, atalho global
- [x] **Agente OpenAI:** LangChain `create_agent` (LangGraph) com memória da conversa
- [ ] **Tools:** RAG, PostgreSQL read-only, e-mail

Sem `OPENAI_API_KEY` configurada, o chat usa um backend de teste
(`core/agent.py::EchoAgent`) e avisa isso na resposta.

## Instalação

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # Linux/macOS: cp .env.example .env
```

Edite o `.env` e preencha `OPENAI_API_KEY=sk-...`. O modelo (padrão `gpt-4.1-mini`)
e a temperatura podem ser trocados em **Configurações → IA / RAG**, sem reiniciar.

## Execução

| Comando | Comportamento |
|---|---|
| `python main.py` | Libera o terminal na hora e segue rodando na bandeja |
| `pythonw main.py` ou duplo clique em `SupAux.pyw` | Windows, sem janela de console |
| `python main.py --foreground` | Fica preso ao terminal, com logs no console (debug) |
| `python main.py --show` | Já abre o chat ao iniciar |

Se o app já estiver aberto, iniciá-lo de novo só traz o chat para a frente
(instância única).

## Como usar

- **Duplo clique** no ícone da bandeja: abre o chat (perto do relógio).
- **Botão direito** no ícone: *Abrir Chat*, *Configurações*, *Sair*.
- **Atalho global** `Ctrl+Shift+Space`: mostra/oculta o chat (configurável).
- **X** ou **Esc** na janela: oculta na bandeja, sem encerrar. Só *Sair* encerra.
- **Enter** envia, **Shift+Enter** quebra linha, **Ctrl+L** inicia nova conversa.

Logs: `%APPDATA%\SupAux\SupAux\supaux.log` (Windows) ou
`~/.local/share/SupAux/SupAux/supaux.log` (Linux).

## Estrutura

```
main.py                 Ponto de entrada: segundo plano, instância única, logging
SupAux.pyw              Atalho Windows (sem console)
core/agent.py           Agente OpenAI (LangChain/LangGraph) + backend de teste
core/config.py          Preferências persistentes (QSettings), sem segredos
gui/tray_app.py         QSystemTrayIcon, menu de contexto, atalho, notificações
gui/chat_window.py      Janela de chat; o agente roda numa QThread
gui/settings_dialog.py  Diálogo de configurações
gui/hotkey.py           Atalho global de teclado (pynput)
gui/theme.py            Tema escuro (QSS) + ícone desenhado via QPainter
tools/                  database_tools.py, email_tools.py (fase 2)
rag/                    ingestion.py, retrieval.py (fase 2)
data/knowledge_base/    Manuais, notas de versão e scripts SQL a indexar
```
