"""/painel-equipe: painel do gestor a partir da auditoria e das notas da pasta da equipe."""
import json
from datetime import datetime

import core.agent as agent_mod
from core import notes, query_log as ql, team_panel as tp
from core.config import AppSettings

NOW = datetime(2026, 10, 2, 15, 0)


def audit(folder, user, entries):
    path = folder / "auditoria" / f"{user}_pc.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(dict(e, usuario=user), ensure_ascii=False)
                              for e in entries) + "\n", encoding="utf-8")


def entry(when, origem="sql", ms=20, erro="", banco="Produção", sql="SELECT 1"):
    return {"quando": when, "origem": origem, "ms": ms, "erro": erro, "banco": banco,
            "sql": sql, "linhas": 1}


def seed(folder):
    audit(folder, "maria", [entry("02/10/2026 09:00:00"), entry("01/10/2026 10:00:00", "ia", 2500,
          sql="SELECT * FROM pedidos | grande"), entry("20/09/2026 10:00:00")])  # a última: fora
    audit(folder, "joao", [entry("02/10/2026 11:00:00", erro="relation x does not exist",
                                 banco="Homologação")])
    notes.NoteBook(folder / "l", folder / "notas", author="maria").add(
        "Padaria Silva | certificado", datetime(2026, 10, 1, 9, 0))
    notes.NoteBook(folder / "l2", folder / "notas", author="joao").add(
        "Padaria Silva | ligou", datetime(2026, 10, 2, 8, 0))
    notes.NoteBook(folder / "l3", folder / "notas", author="joao").add(
        "Mercado Bom | antigo", datetime(2026, 8, 1, 8, 0))  # fora do período


def log_for(folder):
    return ql.QueryLog(folder / "x.jsonl", team_file=folder / "auditoria" / "me_pc.jsonl")


def test_parse_period():
    assert tp.parse_period("") == (7, "últimos 7 dias")
    assert tp.parse_period("hoje") == (1, "hoje")
    assert tp.parse_period("mes") == (30, "últimos 30 dias")
    assert tp.parse_period("14") == (14, "últimos 14 dias")
    assert tp.parse_period("0").startswith("Uso:") and tp.parse_period("abc").startswith("Uso:")
    assert tp.parse_period("9999").startswith("Uso:")


def test_panel_content(tmp_path):
    seed(tmp_path)
    text, table = tp.build(log_for(tmp_path), tmp_path, 7, "últimos 7 dias", NOW)
    assert "**3** consulta(s)" in text and "**2** nota(s) de cliente" in text
    assert "| maria | 2 | 1 | 0 | 1260 ms | 1 |" in text
    assert "| joao | 1 | 0 | 1 | 20 ms | 1 |" in text
    assert "Produção (2), Homologação (1)" in text
    assert "2.5 s — maria em 01/10/2026 10:00:00: `SELECT * FROM pedidos ¦ grande`" in text
    assert "joao: relation x does not exist" in text
    assert "Padaria Silva (2)" in text and "Mercado Bom" not in text
    assert table.columns[0] == "analista" and [r[0] for r in table.rows] == ["maria", "joao"]


def test_panel_today_and_empty(tmp_path):
    seed(tmp_path)
    text, _ = tp.build(log_for(tmp_path), tmp_path, 1, "hoje", NOW)
    assert "**2** consulta(s)" in text and "**1** nota(s)" in text
    empty, table = tp.build(log_for(tmp_path / "vazio"), tmp_path / "vazio", 7, "x", NOW)
    assert "Nenhuma atividade" in empty and table.rows == []


def test_command(workdir, no_openai_key, monkeypatch):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "não está configurada" in agent.invoke("/painel-equipe")
    shared = workdir / "equipe"
    seed(shared)
    monkeypatch.setattr(tp, "datetime", type("D", (datetime,), {"now": classmethod(
        lambda cls, tz=None: NOW)}))
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(shared)))
    assert agent.invoke("/painel-equipe zzz").startswith("Uso:")
    reply = agent.invoke("/painel-equipe semana")
    assert reply.startswith("## 📊 Painel da equipe — últimos 7 dias")
    assert agent._last_result[1] == "painel_equipe"
    exported = agent.invoke("/exportar csv")
    assert "painel_equipe" in exported
    assert "/painel-equipe" in [c[0] for c in agent.completion_catalog().commands]
