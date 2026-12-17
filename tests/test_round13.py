"""Monitores de consultas, relatório do mês e exportar/importar configurações."""
import json
from datetime import datetime, timedelta

import pytest

import core.agent as agent_mod
from core import monitors, report
from core.config import AppSettings, export_settings, import_settings
from tests.conftest import pg_settings
from tools import database_tools as db
from tools import saved_queries as saved

NOW = datetime(2026, 10, 15, 10, 0)


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# -------------------------------- monitores -------------------------------- #
@pytest.fixture
def queries():
    return {
        "bloqueios": saved.SavedQuery("bloqueios", "Bloqueios", "SELECT 1", []),
        "lentas": saved.SavedQuery("lentas", "Lentas", "SELECT :minutos", ["minutos"]),
    }


@pytest.mark.parametrize("spec, minutes", [("5m", 5), ("5", 5), ("1h", 60), ("1h30", 90)])
def test_parse_interval(spec, minutes):
    assert monitors.parse_interval(spec) == minutes


@pytest.mark.parametrize("spec", ["", "0m", "25h", "já"])
def test_parse_interval_rejects(spec):
    with pytest.raises(ValueError):
        monitors.parse_interval(spec)


def test_create_list_and_stop(tmp_path, queries):
    store = monitors.MonitorStore(tmp_path / "m.json")
    assert "Uso:" in monitors.create(store, "bloqueios", queries)
    assert "não encontrada" in monitors.create(store, "xyz 5m", queries)
    assert "intervalo inválido" in monitors.create(store, "bloqueios toda_hora", queries)
    assert "precisa de: `minutos=…`" in monitors.create(store, "lentas 5m", queries)
    assert "Monitorando `bloqueios` a cada 5 min" in monitors.create(store, "bloqueios 5m", queries)
    assert "atualizado" in monitors.create(store, "bloqueios 10m", queries)
    assert "Monitorando" in monitors.create(store, "lentas 15m minutos=5", queries)
    listing = monitors.report(store)
    assert "`bloqueios` | 10 min" in listing and "`lentas` minutos=5" in listing
    assert "aguardando" in listing
    assert "parado" in monitors.report(store, "parar bloqueios")
    assert "Não há monitor" in monitors.report(store, "parar bloqueios")
    assert [m.name for m in store.load()] == ["lentas"]


def test_monitor_limit(tmp_path):
    many = {f"q{i}": saved.SavedQuery(f"q{i}", "", "SELECT 1", []) for i in range(12)}
    store = monitors.MonitorStore(tmp_path / "m.json")
    for i in range(monitors.MAX_MONITORS):
        assert "Monitorando" in monitors.create(store, f"q{i} 5m", many)
    assert "Limite" in monitors.create(store, "q11 5m", many)
    assert "atualizado" in monitors.create(store, "q0 7m", many)  # atualizar não conta


def test_run_due_alerts_only_on_changes(tmp_path, queries, monkeypatch):
    store = monitors.MonitorStore(tmp_path / "m.json")
    monitors.create(store, "bloqueios 5m", queries)
    results = iter([
        db.QueryResult(["pid"], [(10,), (11,)], False),
        db.QueryResult(["pid"], [(10,), (11,)], False),   # igual: sem aviso
        db.QueryResult(["pid"], [(12,)], False),          # mudou: avisa
        db.QueryResult(["pid"], [], False),               # voltou ao normal
        db.QueryResult(["pid"], [], False),               # continua vazio: sem aviso
    ])
    monkeypatch.setattr(saved, "run_saved", lambda *a, **k: next(results))
    cfg = db.DbConfig("h", 1, "d", "u")

    first = monitors.run_due(store, cfg, queries, NOW)
    assert len(first) == 1 and "2 linha(s)" in first[0] and "| 10 |" in first[0]
    assert monitors.run_due(store, cfg, queries, NOW + timedelta(minutes=2)) == []  # não venceu
    assert monitors.run_due(store, cfg, queries, NOW + timedelta(minutes=5)) == []
    changed = monitors.run_due(store, cfg, queries, NOW + timedelta(minutes=10))
    assert "1 linha(s)" in changed[0]
    back = monitors.run_due(store, cfg, queries, NOW + timedelta(minutes=15))
    assert "voltou a ficar vazio" in back[0]
    assert monitors.run_due(store, cfg, queries, NOW + timedelta(minutes=20)) == []
    assert "🟢 vazio" in monitors.report(store)


def test_run_due_errors(tmp_path, queries, monkeypatch):
    store = monitors.MonitorStore(tmp_path / "m.json")
    monitors.create(store, "bloqueios 1m", queries)
    cfg = db.DbConfig("h", 1, "d", "u")

    def offline(*a, **k):
        raise db.DatabaseUnavailable("sem rede")

    monkeypatch.setattr(saved, "run_saved", offline)
    assert monitors.run_due(store, cfg, queries, NOW) == []  # banco fora: sem avisos repetidos
    assert "banco indisponível" in monitors.report(store)

    def broken(*a, **k):
        raise db.QueryRejected("consulta `bloqueios` não encontrada")

    monkeypatch.setattr(saved, "run_saved", broken)
    assert "falhou" in monitors.run_due(store, cfg, queries, NOW + timedelta(minutes=1))[0]
    assert monitors.run_due(store, cfg, queries, NOW + timedelta(minutes=2)) == []  # mesmo erro


def test_removed_monitor_is_not_resurrected(tmp_path, queries, monkeypatch):
    store = monitors.MonitorStore(tmp_path / "m.json")
    monitors.create(store, "bloqueios 5m", queries)

    def run_and_remove(*a, **k):
        store.remove("bloqueios")  # usuário parou enquanto a consulta rodava
        return db.QueryResult(["x"], [(1,)], False)

    monkeypatch.setattr(saved, "run_saved", run_and_remove)
    monitors.run_due(store, db.DbConfig("h", 1, "d", "u"), queries, NOW)
    assert store.load() == []


def test_monitor_commands_in_agent(workdir, no_openai_key):
    (workdir / "data" / "consultas").mkdir(parents=True, exist_ok=True)
    (workdir / "data" / "consultas" / "um.sql").write_text("-- Um\nSELECT 1 AS um",
                                                          encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Monitorando `um`" in agent.invoke("/monitorar um 5m")
    assert "`um`" in agent.invoke("/monitores")
    assert "parado" in agent.invoke("/monitores parar um")


@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_monitor_against_real_database(workdir, no_openai_key):
    cfg = pg_settings()
    (workdir / "data" / "consultas").mkdir(parents=True, exist_ok=True)
    (workdir / "data" / "consultas" / "sempre.sql").write_text(
        "-- Sempre uma linha\nSELECT 'alerta' AS situacao", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(
        save_history=False, pg_host=cfg["host"], pg_port=cfg["port"],
        pg_database=cfg["database"], pg_user=cfg["readonly_user"]))
    agent.invoke("/monitorar sempre 5m")
    alerts = agent.run_due_monitors()
    assert len(alerts) == 1 and "alerta" in alerts[0]
    assert agent.run_due_monitors() == []  # ainda não venceu


def test_worker_and_window_forward_alerts(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent, wait_until

    class MonitorAgent(EchoAgent):
        def run_due_monitors(self):
            return ["🔔 **Monitor `x`:** 1 linha(s)"]

    window = ChatWindow(MonitorAgent())
    try:
        raised = []
        window.alert_raised.connect(raised.append)
        window.check_monitors()
        assert wait_until(app, lambda: raised)
        assert raised == ["🔔 **Monitor `x`:** 1 linha(s)"]
        window._busy = True
        window.check_monitors()  # ocupado respondendo: fica para o próximo ciclo
        app.processEvents()
        assert len(raised) == 1
        window._busy = False
    finally:
        window.shutdown()
        window.deleteLater()


def test_tray_monitor_alert_notification(app):
    from gui import tray_app

    shown = []
    stub = type("Stub", (), {})()
    stub.tray = type("T", (), {"isVisible": lambda self: True,
                               "showMessage": lambda self, title, text, *a: shown.append(text)})()
    stub.do_not_disturb = lambda: False
    stub.to_phone = lambda event, text: None  # 0.83: avisos no celular (testados em test_v083)
    tray_app.TrayApp._on_monitor_alert(stub, "🔔 **Monitor `x`:** 2 linha(s)\n\n| a |")
    assert shown == ["🔔 Monitor x: 2 linha(s)"]


# --------------------------------- relatório -------------------------------- #
def test_parse_month():
    assert report.parse_month("", NOW) == "2026-10"
    assert report.parse_month("anterior", NOW) == "2026-09"
    assert report.parse_month("anterior", datetime(2026, 1, 5)) == "2025-12"
    assert report.parse_month("09/2026", NOW) == "2026-09"
    assert report.parse_month("2026-9", NOW) == "2026-09"
    assert report.parse_month("março", NOW) == "2026-03"
    assert report.parse_month("marco", NOW) == "2026-03"
    with pytest.raises(ValueError):
        report.parse_month("13/2026", NOW)
    with pytest.raises(ValueError):
        report.parse_month("ontem", NOW)


def _conversation(path, *messages):
    body = "# Atendimento SupAux — x\n\n" + "".join(
        f"### {who} — 01/10/2026 10:00:00\n\n{text}\n\n" for who, text in messages)
    path.write_text(body, encoding="utf-8")


def test_monthly_report(tmp_path):
    hist = tmp_path / "conversas"
    hist.mkdir()
    _conversation(hist / "2026-10-01_100000.md",
                  ("Usuário", "erro 1045 no login"), ("SupAux", "Desbloqueie."),
                  ("Usuário", "/rodar bloqueios"), ("SupAux", "| pid |"),
                  ("Usuário", "/rodar bloqueios"), ("Usuário", "/sql SELECT 1"))
    _conversation(hist / "2026-10-02_090000.md", ("Usuário", "impressora\n\ntravou"))
    _conversation(hist / "2026-09-30_090000.md", ("Usuário", "outro mês"))
    fb = tmp_path / "feedback.jsonl"
    fb.write_text("\n".join(json.dumps(e) for e in [
        {"quando": "2026-10-01T10:00:00", "avaliacao": "positiva"},
        {"quando": "2026-10-01T11:00:00", "avaliacao": "negativa"},
        {"quando": "2026-09-01T11:00:00", "avaliacao": "negativa"},
    ]), encoding="utf-8")
    usage = tmp_path / "usage.json"
    usage.write_text(json.dumps({"2026-10": {"input_tokens": 1500, "output_tokens": 300,
                                             "requests": 4}}), encoding="utf-8")
    kb = tmp_path / "kb"
    (kb / "solucoes").mkdir(parents=True)
    (kb / "solucoes" / "2026-10-01_erro.md").write_text("# x", encoding="utf-8")

    text = report.monthly_report("2026-10", hist, fb, usage, kb)
    assert "Relatório de outubro de 2026" in text
    assert "| Atendimentos (conversas) | 2 em 2 dia(s) |" in text
    assert "| Perguntas à IA/base | 2 |" in text
    assert "| Comandos usados | 3 |" in text
    assert "👍 1 · 👎 1 (50% positivas)" in text
    assert "| Soluções salvas na base | 1 |" in text
    assert "1.500 de entrada" in text
    assert "`/rodar` (2)" in text and "`bloqueios` (2)" in text
    assert "/feedback" in text

    assert "Nada registrado em **agosto de 2026**" in report.monthly_report(
        "2026-08", hist, fb, usage, kb)


def test_report_command(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings())
    agent.invoke("/buscar vpn")  # grava o histórico deste mês
    assert "Relatório de" in agent.invoke("/relatorio")
    assert "não entendi o mês" in agent.invoke("/relatorio ontem")


# ---------------------- exportar / importar configurações ------------------- #
def test_export_import_roundtrip(tmp_path):
    source = AppSettings(team_folder=r"\\srv\suporte", llm_model="gpt-4.1", pg_host="db.local",
                         theme="claro", hotkey="<ctrl>+<k>", email_allowed_domains="empresa.com")
    path = tmp_path / "cfg.json"
    count = export_settings(source, path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["formato"] == "SupAux-configuracoes"
    assert "theme" not in payload["configuracoes"] and "hotkey" not in payload["configuracoes"]
    assert count == len(payload["configuracoes"])
    assert not any("password" in k or "senha" in k for k in payload["configuracoes"])

    mine = AppSettings(theme="escuro", font_size=14)
    new, changed = import_settings(path, mine)
    assert new.team_folder == r"\\srv\suporte" and new.pg_host == "db.local"
    assert new.llm_model == "gpt-4.1" and new.email_allowed_domains == "empresa.com"
    assert new.theme == "escuro" and new.font_size == 14  # pessoais: mantidos
    assert set(changed) == {"team_folder", "llm_model", "pg_host", "email_allowed_domains"}


def test_import_is_tolerant_and_strict(tmp_path):
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps({"formato": "SupAux-configuracoes", "configuracoes": {
        "pg_port": "6543", "pg_max_rows": "muitas", "desconhecido": 1, "save_history": "false",
    }}), encoding="utf-8")
    new, changed = import_settings(path, AppSettings())
    assert new.pg_port == 6543 and new.pg_max_rows == AppSettings.pg_max_rows
    assert new.save_history is False and set(changed) == {"pg_port", "save_history"}

    path.write_text('{"outra": "coisa"}', encoding="utf-8")
    with pytest.raises(ValueError, match="não é uma exportação"):
        import_settings(path, AppSettings())
    path.write_text("{quebrado", encoding="utf-8")
    with pytest.raises(ValueError, match="não foi possível ler"):
        import_settings(path, AppSettings())


def test_settings_dialog_import(app, tmp_path, monkeypatch):
    from gui import settings_dialog as sd

    path = tmp_path / "cfg.json"
    export_settings(AppSettings(team_folder="/equipe", pg_database="erp"), path)
    dialog = sd.SettingsDialog(AppSettings())
    monkeypatch.setattr(sd.QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(path), "")))
    monkeypatch.setattr(sd.QMessageBox, "question",
                        staticmethod(lambda *a, **k: sd.QMessageBox.StandardButton.Yes))
    dialog.import_from_file()
    result = dialog.result_settings()
    assert result.team_folder == "/equipe" and result.pg_database == "erp"
    assert dialog.result() == sd.QDialog.DialogCode.Accepted
    dialog.deleteLater()


def test_settings_dialog_export(app, tmp_path, monkeypatch):
    from gui import settings_dialog as sd

    target = tmp_path / "saida.json"
    dialog = sd.SettingsDialog(AppSettings(team_folder="/x"))
    monkeypatch.setattr(sd.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))
    monkeypatch.setattr(sd.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    dialog.export_to_file()
    assert json.loads(target.read_text(encoding="utf-8"))["configuracoes"]["team_folder"] == "/x"
    dialog.deleteLater()
