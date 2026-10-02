"""Gera as telas do manual do usuário (docs/manual/img/*.png).

Abre as janelas reais do SupAux sem precisar de banco, IA ou rede: um agente de
demonstração devolve respostas no mesmo formato das verdadeiras, e cada cena é
fotografada com `QWidget.grab()`. Rode de novo depois de mudar a interface:

    python scripts/gerar_manual.py               # atualiza docs/manual/img
    python scripts/gerar_manual.py --saida pasta # grava em outra pasta

Funciona sem tela (QT_QPA_PLATFORM=offscreen). Para os emojis aparecerem nas
imagens, o computador precisa de uma fonte de emoji (no Windows já vem).
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "manual" / "img"
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FIXED_NOW = datetime(2026, 10, 1, 9, 41)
MODEL = "gpt-4.1-mini"  # mesmo modelo padrão das Configurações


class _FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):  # horário igual em todas as telas
        return FIXED_NOW


# --------------------------------------------------------------------------- #
# Respostas de demonstração (mesmo formato das respostas reais)
# --------------------------------------------------------------------------- #
ANSWERS = {
    "nota": (
        "A **rejeição 539** significa *duplicidade de NF-e com diferença na chave de acesso*: "
        "a SEFAZ já recebeu uma nota com o mesmo número e série.\n\n"
        "**Como resolver:**\n"
        "1. Consulte a nota pela chave no portal da SEFAZ.\n"
        "2. Se ela já estiver **autorizada**, só atualize a situação no sistema "
        "(Notas → Atualizar status).\n"
        "3. Se não estiver, corrija a numeração e transmita de novo.\n\n"
        "**Fontes:** `manual_nfe.pdf` (p. 12) · `solucoes/2026-09-12_rejeicao_539.md`"),
    "/sql": (
        "| login | bloqueado_ate | senha_expira_em |\n|---|---|---|\n"
        "| maria | 2026-10-01 10:30 | 2026-12-31 |\n"
        "| joao | NULL | 2026-10-05 |\n\n*2 linha(s).*"),
    "/explicar-sql": (
        "## O que a consulta faz\n\n"
        "**Em palavras simples:** Lista os pedidos em aberto, do mais novo para o mais "
        "antigo. Está lenta porque a tabela de pedidos é lida inteira.\n\n"
        "- **Lê de:** `pedidos`\n- **Retorna:** `id`, `cliente_id`, `total`\n"
        "- **Filtra:** `status = 'ABERTO'`\n- **Ordena por:** `criado_em DESC`\n\n"
        "**Plano do banco** (estimado com EXPLAIN, a consulta não foi executada):\n\n"
        "```\n→ Sort — ~48.210 linha(s); ordem: criado_em DESC\n"
        "  → Seq Scan em pedidos — ~48.210 linha(s)\n```\n\n"
        "⚠ Leitura completa da tabela `pedidos` (~48.210 linhas). Sugestão para o DBA avaliar "
        "(o SupAux não executa): `CREATE INDEX CONCURRENTLY idx_pedidos_status ON pedidos "
        "(status);`"),
    "/saude-banco": (
        "## Saúde do banco **Produção** — 🔴 há sessões travadas agora\n\n"
        "| | Verificação | Situação |\n|---|---|---|\n"
        "| ✅ | Conexões | 37 de 100 (37%), 5 executando agora |\n"
        "| 🔴 | Bloqueios | 1 sessão(ões) travada(s) esperando outra |\n"
        "| ⚠ | Consultas longas | 1 rodando há mais de 5 min |\n"
        "| ✅ | Transações esquecidas | nenhuma |\n"
        "| ✅ | Cache | 99.4% das leituras vêm da memória |\n"
        "| ℹ | Tamanho | 18 GB |\n\n"
        "**Bloqueios:**\n- pid 4120 (erp), há 2 min, esperando o pid 3987: "
        "`UPDATE pedidos SET status = 'FATURADO' WHERE id = 99812`\n\n"
        "*Quem está travando é o pid em \"esperando o pid\". Encerrar sessões é com o DBA: "
        "o SupAux só lê.*"),
    "/onde-esta": (
        "## Onde aparece “C-10482”\n\n| Tabela | Coluna | Linhas |\n|---|---|---|\n"
        "| `clientes` | `codigo` | 1 |\n| `pedidos` | `cliente_codigo` | 14 |\n"
        "| `vendas.titulos` | `cliente` | 3 |\n\n"
        "Para ver as linhas: `/sql SELECT * FROM \"public\".\"clientes\" WHERE "
        "\"codigo\"::text = 'C-10482' LIMIT 20`\n\n"
        "*42 tabela(s) verificada(s), comparação exata (maiúsculas e espaços contam).*"),
    "/painel-equipe": (
        "## 📊 Painel da equipe — últimos 7 dias (desde 26/09/2026)\n\n"
        "**412** consulta(s) ao banco, **37** nota(s) de cliente, **4** analista(s) ativo(s).\n\n"
        "| Analista | Consultas | Pela IA | Com erro | Tempo médio | Notas |\n|---|---|---|---|---|---|\n"
        "| maria | 168 | 71 | 3 | 142 ms | 15 |\n| joao | 121 | 40 | 9 | 380 ms | 11 |\n"
        "| ana | 94 | 52 | 1 | 95 ms | 8 |\n| pedro | 29 | 6 | 0 | 210 ms | 3 |\n\n"
        "**Consultas por banco:** Produção (338), Homologação (74)\n\n"
        "**Consultas mais lentas:**\n\n"
        "- 4.2 s — joao em 30/09/2026 14:12:08: `SELECT * FROM pedidos WHERE status = 'ABERTO'`\n\n"
        "**Clientes com mais notas:** Padaria Silva (6), Mercado Bom (4), Farmácia Central (3)"),
    "/recebidos": (
        "**Caixa de entrada** (2 não lido(s)) — `/recebidos <nº>` abre e marca como lido, "
        "`/recebidos limpar` marca todos:\n\n"
        "| Nº | De | Quando | Tipo | Início |\n|---|---|---|---|---|\n"
        "| 1 | ana | 02/10/2026 09:30 | 📨 atendimento | Atendimento passado por ana Recado: "
        "cliente aguarda retorno até 17h… |\n"
        "| 2 | pedro | 01/10/2026 16:05 | ⏰ lembrete | Retornar ao cliente Silva (de pedro) |"),
    "/resumo": (
        "## Problema relatado\n- Cliente Padaria Pão Quente não conseguia emitir NF-e "
        "(rejeição 539).\n\n## Diagnóstico\n- Nota nº 4821 já autorizada na SEFAZ; o sistema "
        "não tinha atualizado a situação.\n\n## Solução / ações realizadas\n- Status "
        "atualizado em Notas → Atualizar status.\n\n## Próximos passos\n- Nenhum.\n\n"
        "*Duração do atendimento: 12 min (09:29 → 09:41).*"),
    "/consultas-executadas": (
        "**Últimas consultas executadas** — `/consultas-executadas <nº>` mostra o SQL "
        "completo:\n\n| Nº | Quando | Origem | Banco | Linhas | Tempo | Consulta |\n"
        "|---|---|---|---|---|---|---|\n"
        "| 1 | 09:40:12 | IA | Produção | 3 | 41 ms | `SELECT count(*) FROM pedidos` |\n"
        "| 2 | 09:35:02 | /sql | Produção | 2 | 18 ms | `SELECT login FROM usuarios` |\n"
        "| 3 | 09:31:47 | /rodar | Homologação | 0 | 22 ms | `SELECT pid, state FROM…` |"),
}


class ManualAgent:
    """Agente de demonstração: só o que a janela de chat usa."""

    def __init__(self, catalog=None):
        self.confirm_email = None
        self.on_progress = None
        self.on_token = None
        self._cancel = threading.Event()
        self._catalog = catalog

    def cancel(self):
        self._cancel.set()

    def reset(self):
        pass

    def status(self):
        return f"Online · {MODEL}", True

    def completion_catalog(self):
        return self._catalog

    def invoke(self, message, images=None):
        return answer_for(message)


def answer_for(message: str) -> str:
    key = message.split(" ", 1)[0] if message.startswith("/") else "nota"
    return ANSWERS.get(key, ANSWERS["nota"])


# --------------------------------------------------------------------------- #
# Cenas
# --------------------------------------------------------------------------- #
class Studio:
    def __init__(self, app, catalog, out: Path = OUT):
        self.app = app
        self.catalog = catalog
        self.out = out
        out.mkdir(parents=True, exist_ok=True)

    def settle(self, rounds: int = 30) -> None:
        for _ in range(rounds):
            self.app.processEvents()

    def save(self, widget, name: str) -> None:
        self.settle()
        widget.grab().save(str(self.out / f"{name}.png"))
        print("  ok", name)

    def chat(self, height: int = 640, width: int = 480):
        from gui.chat_window import ChatWindow

        window = ChatWindow(ManualAgent(self.catalog))
        window.resize(width, height)
        window._on_status_changed(f"Online · {MODEL}", True)
        if self.catalog is not None:
            window._set_catalog(self.catalog)
        window.show()
        self.settle()
        return window

    def converse(self, window, question: str, display: str | None = None,
                 answer: str | None = None) -> None:
        window.add_message(display or question, "user")
        window._last_question = question
        window._busy = True
        window._on_response(answer if answer is not None else answer_for(question))
        self.settle()
        window.scroll_to_bottom()

    def close(self, window) -> None:
        window.shutdown()
        window.deleteLater()
        self.settle()


class _TrayStub:
    """Só o necessário para montar o menu verdadeiro da bandeja (ações não são usadas)."""

    def __init__(self, chat, settings):
        self.chat, self.settings = chat, settings

    def __getattr__(self, name):
        return lambda *a, **k: None


def scene_tray(studio: Studio) -> None:
    from types import MethodType

    from core.config import AppSettings
    from gui.tray_app import TrayApp

    window = studio.chat()
    stub = _TrayStub(window, AppSettings())
    stub._build_dnd_menu = MethodType(TrayApp._build_dnd_menu, stub)
    menu = TrayApp._build_menu(stub)
    menu.adjustSize()
    menu.show()
    studio.save(menu, "01_bandeja")
    menu.close()
    studio.close(window)


def scene_chat(studio: Studio) -> None:
    window = studio.chat(560)
    studio.save(window, "02_chat_inicio")
    studio.close(window)

    window = studio.chat(700)
    studio.converse(window, "cliente Padaria Pão Quente não consegue emitir nota, rejeição 539")
    studio.save(window, "03_pergunta")
    studio.close(window)

    window = studio.chat(520)
    window.input.setPlainText("/ro")
    window.input.moveCursor(window.input.textCursor().MoveOperation.End)
    window.input.setFocus()
    studio.settle()
    if hasattr(window.input, "_update_completion"):
        window.input._update_completion()
    window.completer.refresh()
    studio.save(window, "04_autocompletar")
    studio.close(window)


def scene_database(studio: Studio) -> None:
    window = studio.chat(560)
    studio.converse(window, "/sql SELECT login, bloqueado_ate, senha_expira_em FROM usuarios")
    studio.save(window, "05_sql_resultado")
    studio.close(window)

    for name, question, height in (
            ("06_explicar_sql", "/explicar-sql SELECT id, cliente_id, total FROM pedidos "
                                "WHERE status = 'ABERTO' ORDER BY criado_em DESC", 760),
            ("07_saude_banco", "/saude-banco", 720),
            ("08_onde_esta", "/onde-esta C-10482", 600),
            ("09_consultas_executadas", "/consultas-executadas", 600)):
        window = studio.chat(height, {"06_explicar_sql": 680, "08_onde_esta": 480,
                                                      "09_consultas_executadas": 720}.get(name, 560))
        studio.converse(window, question)
        studio.save(window, name)
        studio.close(window)


def scene_service(studio: Studio) -> None:
    window = studio.chat(720)
    studio.converse(window, "/resumo")
    studio.save(window, "10_resumo")
    studio.close(window)

    window = studio.chat(1000, 520)
    studio.converse(window, "/ajuda", answer=_help_text())
    studio.save(window, "11_ajuda")
    studio.close(window)


def _help_text() -> str:
    from core import help as command_help

    return command_help.short_help()


def scene_team(studio: Studio) -> None:
    for name, question, height, width in (
            ("20_painel_equipe", "/painel-equipe semana", 640, 600),
            ("21_recebidos", "/recebidos", 480, 520)):
        window = studio.chat(height, width)
        studio.converse(window, question)
        studio.save(window, name)
        studio.close(window)


def scene_confirmations(studio: Studio) -> None:
    from PyQt6.QtWidgets import QMessageBox

    from core.tickets import TicketDraft
    from gui.chat_window import ConfirmationRequest
    from tools.email_tools import EmailDraft

    window = studio.chat(560)
    shots = []

    def fake_exec(box):  # em vez de esperar o clique, fotografa a caixa
        box.show()
        studio.settle()
        studio.save(box, shots.pop(0))
        box.close()
        return 0

    original = QMessageBox.exec
    QMessageBox.exec = fake_exec
    try:
        shots.append("12_confirmar_email")
        window._confirm_email(ConfirmationRequest(EmailDraft(
            ["financeiro@padaria.com.br"], "Retorno do atendimento - NF-e 4821",
            "Olá! A nota 4821 já estava autorizada; atualizamos a situação no sistema.")))
        shots.append("13_confirmar_chamado")
        window._confirm_email(ConfirmationRequest(TicketDraft(
            "NF-e rejeição 539 na Padaria Pão Quente", "Resumo do atendimento…",
            "Padaria Pão Quente", "https://chamados.empresa.com.br/api/chamados")))
    finally:
        QMessageBox.exec = original
    studio.close(window)


def scene_settings(studio: Studio) -> None:
    from PyQt6.QtWidgets import QTabWidget

    from core.config import AppSettings
    from gui.settings_dialog import SettingsDialog

    settings = AppSettings(
        knowledge_base_dir=r"C:\SupAux\base_conhecimento", pg_host="srv-banco.empresa.local",
        pg_database="erp", pg_user="suporte_leitura", smtp_host="smtp.office365.com",
        team_folder=r"\\servidor\SupAux", team_retention_days=365,
        email_default_to="suporte@empresa.com.br",
        ticket_webhook_url="https://chamados.empresa.com.br/api/chamados")
    dialog = SettingsDialog(settings)
    dialog.resize(640, dialog.sizeHint().height())
    dialog.show()
    tabs = dialog.findChild(QTabWidget)
    for index, name in enumerate(("14_config_geral", "15_config_ia", "16_config_banco",
                                  "17_config_email")):
        tabs.setCurrentIndex(index)
        studio.save(dialog, name)
    dialog.close()
    dialog.deleteLater()


def scene_api_key(studio: Studio) -> None:
    from core.config import AppSettings
    from gui.setup_wizard import ApiKeyDialog

    dialog = ApiKeyDialog(Path(".env"), AppSettings())
    dialog.show()
    studio.save(dialog, "18_chave_ia")
    dialog.close()


def scene_light_theme(studio: Studio) -> None:
    from gui import theme

    theme.apply_theme(studio.app, "claro", 10)
    window = studio.chat(640)
    studio.converse(window, "cliente Padaria Pão Quente não consegue emitir nota, rejeição 539")
    studio.save(window, "19_tema_claro")
    studio.close(window)
    theme.apply_theme(studio.app, "escuro", 10)


def build_catalog():
    from core import completion
    from core.help import full_help

    return completion.Catalog(
        commands=completion.commands_from_help(full_help()),
        args={"/rodar": [("bloqueios", "Sessões bloqueando outras"),
                         ("sessoes_lentas", "Consultas rodando há mais de N minutos")]})


def main(argv: list[str] | None = None) -> None:
    import argparse

    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication

    for stream in (sys.stdout, sys.stderr):  # console do Windows (cp1252) não quebra
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Gera as telas do manual do usuário.")
    parser.add_argument("--saida", type=Path, default=OUT, help="pasta das imagens")
    out = parser.parse_args(argv).saida.resolve()
    work = Path(tempfile.mkdtemp(prefix="supaux_manual_"))
    os.chdir(work)  # nada de data/ ou configurações reais é tocado
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(work))

    import gui.chat_window as chat_window
    chat_window.datetime = _FixedDatetime

    from gui import theme

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    from main import install_translations

    install_translations(app)  # botões dos diálogos em português, como no programa
    theme.apply_theme(app, "escuro", 10)
    studio = Studio(app, build_catalog(), out)
    print(f"Gerando telas em {out}")
    try:
        for scene in (scene_tray, scene_chat, scene_database, scene_service,
                      scene_team, scene_confirmations, scene_settings, scene_api_key,
                      scene_light_theme):
            scene(studio)
    finally:
        os.chdir(ROOT)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
