"""Exportar resultado do banco, lembretes e perguntar sobre o texto copiado."""
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import export, reminders
from core.config import AppSettings
from tests.conftest import pg_settings
from tests.fake_llm import ScriptedChatModel
from tools.database_tools import QueryResult

NOW = datetime(2026, 9, 30, 10, 0, 0)
RESULT = QueryResult(
    columns=["login", "bloqueado_ate", "saldo", "tentativas"],
    rows=[("maria", datetime(2026, 9, 30, 9, 0, tzinfo=timezone.utc), Decimal("10.50"), 3),
          ("joão; silva", None, Decimal("0"), 0)],
    truncated=False,
)


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# ------------------------------ exportação --------------------------------- #
def test_export_csv_opens_in_brazilian_excel(tmp_path):
    path = export.export_result(RESULT, "csv", "Sessões do usuário", tmp_path, now=NOW)
    assert path.name == "2026-09-30_100000_sessoes_do_usuario.csv"
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM: acentos corretos no Excel
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines(), delimiter=";"))
    assert rows[0] == RESULT.columns
    assert rows[2][0] == "joão; silva" and rows[2][1] == ""
    # mesmo segundo: não sobrescreve
    again = export.export_result(RESULT, "csv", "Sessões do usuário", tmp_path, now=NOW)
    assert again.name.endswith("_2.csv")


def test_export_xlsx_keeps_types(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    result = QueryResult(["dia", "valor", "dados"], [(date(2026, 1, 2), 5, {"a": 1})], True)
    path = export.export_result(result, "xlsx", "consulta", tmp_path, now=NOW)
    wb = openpyxl.load_workbook(path)
    ws = wb["Resultado"]
    assert [c.value for c in ws[1]] == ["dia", "valor", "dados"]
    assert ws["A2"].value.date() == date(2026, 1, 2) and ws["B2"].value == 5
    assert ws["C2"].value == "{'a': 1}"
    assert ws["A1"].font.bold and ws.freeze_panes == "A2"
    info = {row[0].value: row[1].value for row in wb["Consulta"].iter_rows()}
    assert info["Linhas"] == 1 and "truncado" in info["Aviso"]
    # datas com fuso (timestamptz) também exportam
    export.export_result(RESULT, "xlsx", "tz", tmp_path, now=NOW)


def test_export_rejects_unknown_format(tmp_path):
    with pytest.raises(ValueError, match="não suportado"):
        export.export_result(RESULT, "pdf", "x", tmp_path)


def test_export_command_without_result(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Nada para exportar" in agent.invoke("/exportar")


def test_export_command_uses_last_result(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent._keep("sessoes_lentas")(RESULT)
    reply = agent.invoke("/exportar csv")
    assert "2 linha(s) de **sessoes_lentas**" in reply
    files = list((workdir / "data" / "exportacoes").glob("*_sessoes_lentas.csv"))
    assert len(files) == 1 and files[0].resolve().as_uri() in reply
    assert "não suportado" in agent.invoke("/exportar pdf")
    agent._keep("vazio")(QueryResult([], [], False))  # sem colunas: mantém o anterior
    assert "sessoes_lentas" in agent.invoke("/exportar csv")


@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_export_after_real_query(workdir, no_openai_key):
    cfg = pg_settings()
    settings = AppSettings(save_history=False, pg_host=cfg["host"], pg_port=cfg["port"],
                           pg_database=cfg["database"], pg_user=cfg["readonly_user"])
    agent = agent_mod.build_agent(settings)
    agent.invoke("/sql SELECT 1 AS um, 'dois' AS dois")
    reply = agent.invoke("/exportar csv")
    assert "1 linha(s) de **sql**" in reply
    agent.invoke("/sql DELETE FROM x")  # bloqueada: não substitui o último resultado
    assert "**sql**" in agent.invoke("/exportar csv")


# ------------------------------- lembretes --------------------------------- #
@pytest.mark.parametrize("spec, expected", [
    ("30m", NOW + timedelta(minutes=30)),
    ("45min", NOW + timedelta(minutes=45)),
    ("30", NOW + timedelta(minutes=30)),
    ("2h", NOW + timedelta(hours=2)),
    ("1h30", NOW + timedelta(minutes=90)),
    ("1h30m", NOW + timedelta(minutes=90)),
    ("14:30", NOW.replace(hour=14, minute=30)),
    ("9:15", NOW.replace(hour=9, minute=15) + timedelta(days=1)),  # já passou: amanhã
])
def test_parse_when(spec, expected):
    assert reminders.parse_when(spec, NOW) == expected


@pytest.mark.parametrize("spec", ["", "amanhã", "0m", "25:00", "999h", "h"])
def test_parse_when_rejects(spec):
    with pytest.raises(ValueError):
        reminders.parse_when(spec, NOW)


def test_reminder_store_roundtrip(tmp_path):
    store = reminders.ReminderStore(tmp_path / "lembretes.json")
    first = store.add(NOW + timedelta(minutes=5), "ligar para a Maria")
    second = store.add(NOW + timedelta(minutes=1), "checar backup")
    assert (first.id, second.id) == (1, 2)
    assert [r.id for r in store.pending()] == [2, 1]  # ordem de vencimento
    assert store.pop_due(NOW) == []
    due = store.pop_due(NOW + timedelta(minutes=2))
    assert [r.text for r in due] == ["checar backup"]
    assert [r.id for r in reminders.ReminderStore(tmp_path / "lembretes.json").pending()] == [1]
    assert store.cancel(1).text == "ligar para a Maria"
    assert store.cancel(1) is None and store.pending() == []


def test_corrupt_reminder_file_is_ignored(tmp_path):
    path = tmp_path / "lembretes.json"
    path.write_text("{não é json", encoding="utf-8")
    assert reminders.ReminderStore(path).pending() == []


def test_reminder_commands(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("/lembrar 30m retornar ao cliente do chamado 123")
    assert "Lembrete #1" in reply and "retornar ao cliente" in reply
    assert "Uso:" in agent.invoke("/lembrar 30m")
    assert "não entendi" in agent.invoke("/lembrar depois ligar")
    listing = agent.invoke("/lembretes")
    assert "| 1 |" in listing and "chamado 123" in listing
    assert "cancelado" in agent.invoke("/lembretes cancelar 1")
    assert "não existe" in agent.invoke("/lembretes cancelar 1")
    assert "Nenhum lembrete pendente" in agent.invoke("/lembretes")
    assert (workdir / "data" / "lembretes.json").exists()


def test_reminder_report_formats_days():
    store = type("S", (), {})()
    store.pending = lambda: [
        reminders.Reminder(1, (NOW + timedelta(hours=1)).isoformat(), "a|b"),
        reminders.Reminder(2, (NOW + timedelta(days=1)).isoformat(), "amanhã"),
        reminders.Reminder(3, (NOW + timedelta(days=3)).isoformat(), "depois"),
    ]
    text = reminders.report(store, "", NOW)
    assert "hoje às 11:00" in text and "amanhã às 10:00" in text and "03/10 às 10:00" in text
    assert "a/b" in text  # "|" não quebra a tabela


def test_llm_can_create_reminder(workdir, monkeypatch):
    import langchain_openai

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[
        AIMessage("", tool_calls=[{"name": "criar_lembrete", "id": "c1",
                                   "args": {"quando": "15m", "texto": "ver fila"}}]),
        AIMessage("Combinado, te aviso em 15 minutos."),
    ])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("me lembre de ver a fila em 15 min") == "Combinado, te aviso em 15 minutos."
    assert [r.text for r in agent.reminders.pending()] == ["ver fila"]


def test_tray_shows_due_reminders(app, workdir):
    from gui import tray_app

    added, shown = [], []

    class FakeChat:
        def add_message(self, text, role):
            added.append(text)

        def show_and_raise(self):
            shown.append("chat")

    class FakeTray:
        def isVisible(self):
            return True

        def showMessage(self, title, text, *args):
            shown.append(text)

    store = reminders.ReminderStore()
    store.add(datetime.now() - timedelta(minutes=10), "ligar para o cliente")
    store.add(datetime.now() + timedelta(hours=1), "mais tarde")
    stub = type("Stub", (), {})()
    stub.chat, stub.tray, stub.reminders = FakeChat(), FakeTray(), store
    stub.do_not_disturb = lambda: False
    stub.to_phone = lambda event, text: None  # 0.83: avisos no celular (testados em test_v083)
    tray_app.TrayApp.check_reminders(stub)
    assert len(added) == 1 and "ligar para o cliente" in added[0] and "era para" in added[0]
    assert shown and "ligar para o cliente" in shown[0]
    tray_app.TrayApp.check_reminders(stub)
    assert len(added) == 1  # não repete
    assert [r.text for r in store.pending()] == ["mais tarde"]


# --------------------------- texto copiado --------------------------------- #
def test_ask_about_prefills_the_input(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        window.ask_about("ORA-01017: invalid username/password")
        text = window.input.toPlainText()
        assert text.startswith("Me ajude com isto:\n```\nORA-01017")
        assert window.input.textCursor().atEnd()
        window.ask_about("tem ``` dentro")
        assert "~~~" in window.input.toPlainText()
    finally:
        window.shutdown()
        window.deleteLater()


def test_tray_ask_about_clipboard(app):
    from PyQt6.QtWidgets import QApplication

    from gui import tray_app

    calls = []

    class FakeChat:
        def ask_about(self, text):
            calls.append(("ask", text))

        def show_and_raise(self):
            calls.append(("show", None))

        def add_message(self, text, role):
            calls.append((role, text))

    stub = type("Stub", (), {})()
    stub.chat = FakeChat()
    QApplication.clipboard().setText("")
    tray_app.TrayApp.ask_about_clipboard(stub)
    assert calls[-1][0] == "error" and "vazia" in calls[-1][1]
    QApplication.clipboard().setText("x" * (tray_app.MAX_CLIPBOARD_CHARS + 50))
    tray_app.TrayApp.ask_about_clipboard(stub)
    assert calls[-1][0] == "ask" and calls[-1][1].endswith("[…texto cortado…]")
