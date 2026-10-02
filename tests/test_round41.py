"""Retenção (LGPD) dos dados da equipe e desempenho com a pasta cheia."""
import json
import time
from datetime import datetime, timedelta

import core.agent as agent_mod
from core import handoff, notes, query_log as ql, team, team_panel
from core.config import AppSettings, export_settings, import_settings

NOW = datetime(2026, 10, 2, 12, 0)


def write_audit(path, whens, user="ana"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps({"quando": w, "origem": "sql", "sql": "SELECT 1",
                                          "usuario": user, "ms": 5}) for w in whens) + "\n",
                    encoding="utf-8")


def test_purge_file(tmp_path):
    path = tmp_path / "a.jsonl"
    write_audit(path, ["01/01/2026 10:00:00", "01/10/2026 10:00:00", "02/10/2026 09:00:00"])
    path.write_text(path.read_text(encoding="utf-8") + "linha quebrada\n", encoding="utf-8")
    assert ql.purge_file(path, 0, NOW) == 0
    assert ql.purge_file(path, 30, NOW) == 1
    remaining = path.read_text(encoding="utf-8")
    assert "01/01/2026" not in remaining and "01/10/2026" in remaining
    assert "linha quebrada" in remaining  # ilegível: não mexe
    assert ql.purge_file(path, 30, NOW) == 0
    assert ql.purge_file(tmp_path / "nao_existe.jsonl", 30, NOW) == 0


def test_purge_own_only_touches_my_files(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPAUX_USUARIO", "ana")
    mine = team.audit_file(tmp_path)
    write_audit(mine, ["01/01/2026 10:00:00", "02/10/2026 09:00:00"])
    other = tmp_path / "auditoria" / "joao_pc9.jsonl"
    write_audit(other, ["01/01/2026 10:00:00"], user="joao")
    handoff.send(tmp_path, "joao", "ana", "atendimento", "velho", now=datetime(2026, 1, 1, 8, 0))
    handoff.send(tmp_path, "joao", "ana", "atendimento", "novo", now=datetime(2026, 10, 1, 8, 0))
    handoff.send(tmp_path, "joao", "ana", "atendimento", "nao lido velho",
                 now=datetime(2026, 1, 2, 8, 0))
    items = handoff.pending(tmp_path, "ana")  # em ordem de data: velho, não lido velho, novo
    handoff.mark_read(items[0])
    handoff.mark_read(items[2])
    notes.NoteBook(tmp_path / "l", tmp_path / "notas", author="ana").add(
        "Cliente X | nota antiga", datetime(2026, 1, 1, 8, 0))

    assert team.purge_own(None, 30, NOW) == {"auditoria": 0, "caixa": 0}
    assert team.purge_own(tmp_path, 0, NOW) == {"auditoria": 0, "caixa": 0}
    assert team.purge_own(tmp_path, 30, NOW) == {"auditoria": 1, "caixa": 1}
    assert "02/10/2026" in mine.read_text(encoding="utf-8")
    assert "01/01/2026" in other.read_text(encoding="utf-8")  # arquivo do colega: intacto
    assert [i.text for i in handoff.pending(tmp_path, "ana")] == ["nao lido velho"]  # não lido fica
    assert (tmp_path / "caixa" / "ana" / "lidos").glob("*.json")  # o lido recente também fica
    assert len(list((tmp_path / "caixa" / "ana" / "lidos").glob("*.json"))) == 1
    assert notes.NoteBook(tmp_path / "l", tmp_path / "notas").load("Cliente X")[1]  # notas ficam


def test_setting_is_shared_by_default_config_and_dialog(tmp_path):
    path = tmp_path / team.DEFAULTS_FILE
    export_settings(AppSettings(team_retention_days=365), path)
    updated, changed = import_settings(path, AppSettings())
    assert updated.team_retention_days == 365 and "team_retention_days" in changed

    from PyQt6.QtWidgets import QApplication

    from gui.settings_dialog import SettingsDialog

    app = QApplication.instance() or QApplication([])
    dialog = SettingsDialog(AppSettings(team_retention_days=180))
    assert dialog.team_retention.value() == 180
    dialog.team_retention.setValue(0)
    assert dialog.result_settings().team_retention_days == 0
    dialog.deleteLater()
    assert app is not None


def test_warmup_reports_purge_and_status(workdir, no_openai_key, monkeypatch):
    monkeypatch.setenv("SUPAUX_USUARIO", "ana")
    shared = workdir / "equipe"
    old = (datetime.now() - timedelta(days=400)).strftime("%d/%m/%Y %H:%M:%S")
    write_audit(team.audit_file(shared), [old, datetime.now().strftime("%d/%m/%Y %H:%M:%S")])
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(shared),
                                              team_retention_days=365))
    assert "1 consulta(s) da auditoria" in (agent.warmup() or "")
    assert "**Retenção dos dados da equipe:** 365 dias" in agent.invoke("/equipe")
    assert "sem limite" in team.status_report(AppSettings(team_folder=str(shared)), "0.0.0")


def test_big_team_folder_is_fast(tmp_path):
    """Pasta cheia: 8 analistas × 1500 consultas e 200 clientes × 3 analistas com notas."""
    people = [f"analista{i}" for i in range(8)]
    for person in people:
        write_audit(tmp_path / "auditoria" / f"{person}_pc.jsonl",
                    [f"{1 + n % 28:02d}/09/2026 {n % 24:02d}:00:00" for n in range(1500)], person)
    for c in range(200):
        for person in people[:3]:
            notes.NoteBook(tmp_path / "l", tmp_path / "notas", author=person).add(
                f"Cliente {c} | nota de {person}", datetime(2026, 9, 20, 9, 0))
    qlog = ql.QueryLog(tmp_path / "x.jsonl", team_file=tmp_path / "auditoria" / "me_pc.jsonl")
    started = time.monotonic()
    text, table = team_panel.build(qlog, tmp_path, 60, "últimos 60 dias", NOW)
    assert time.monotonic() - started < 10  # folga grande: só pega regressão séria
    assert "**12000** consulta(s)" in text and "**600** nota(s)" in text
    assert len(table.rows) == 8
    started = time.monotonic()
    assert len(notes.NoteBook(tmp_path / "l", tmp_path / "notas").names()) == 200
    assert time.monotonic() - started < 10
