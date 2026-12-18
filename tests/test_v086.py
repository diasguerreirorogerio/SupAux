"""v0.86.0: /revisar-base — documentos antigos, sem uso ou mal avaliados, com sugestão."""
import os
from datetime import datetime, timedelta

import core.agent as agent_mod
from core import kb_review
from core.config import AppSettings

NOW = datetime(2026, 12, 17, 10, 0, 0)


def _doc(folder, name, months_ago):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("conteúdo", encoding="utf-8")
    stamp = (NOW - timedelta(days=30 * months_ago)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def _use(source, days_ago, question="pergunta"):
    return {"quando": (NOW - timedelta(days=days_ago)).isoformat(timespec="seconds"),
            "pergunta": question, "fontes": [source]}


def test_parse_args():
    assert kb_review.parse_args("") == (6, "")
    assert kb_review.parse_args("3 xlsx") == (3, "xlsx")
    assert kb_review.parse_args("12m") == (12, "")
    assert kb_review.parse_args("ontem").startswith("Uso:")
    assert kb_review.parse_args("0").startswith("Uso:")


def test_review_reasons_and_order(tmp_path):
    for name, age in (("ruim.md", 1), ("antigo_usado.md", 20), ("esquecido.md", 2), ("nunca.md", 2),
                      ("antigo_pouco.md", 18), ("em_dia.md", 1)):
        _doc(tmp_path, name, age)
    usage = [_use("ruim.md", 10, "erro x"), _use("ruim.md", 11, "erro y")]
    usage += [_use("antigo_usado.md", d) for d in range(1, 7)]
    usage += [_use("esquecido.md", 300), _use("antigo_pouco.md", 20), _use("em_dia.md", 5)]
    feedback = [{"quando": usage[0]["quando"], "pergunta": "erro x", "avaliacao": "negativa"},
                {"quando": usage[1]["quando"], "pergunta": "Erro  Y", "avaliacao": "negativa"}]
    items = kb_review.review(["em_dia.md", "nunca.md", "esquecido.md", "antigo_pouco.md", "antigo_usado.md",
                              "ruim.md"], usage, feedback, lambda s: tmp_path / s, now=NOW)
    assert [(i.source, i.reason) for i in items] == [
        ("ruim.md", "avaliacao"), ("antigo_usado.md", "usado_antigo"), ("nunca.md", "sem_uso"),
        ("esquecido.md", "sem_uso"), ("antigo_pouco.md", "antigo")]
    assert "2 👎 contra 0 👍" in items[0].suggestion
    assert "nunca entrou numa resposta" in items[2].suggestion
    assert "sem uso há mais de 6 meses" in items[3].suggestion
    assert items[3].last_use.date() == (NOW - timedelta(days=300)).date()


def test_months_change_the_cut(tmp_path):
    _doc(tmp_path, "doc.md", 1)
    usage = [_use("doc.md", 120)]
    assert kb_review.review(["doc.md"], usage, [], lambda s: tmp_path / s, months=6, now=NOW) == []
    items = kb_review.review(["doc.md"], usage, [], lambda s: tmp_path / s, months=3, now=NOW)
    assert items[0].reason == "sem_uso" and "há mais de 3 meses" in items[0].suggestion


def test_missing_file_is_not_called_old(tmp_path):
    items = kb_review.review(["sumiu.md"], [_use("sumiu.md", 400)], [], lambda s: tmp_path / s, now=NOW)
    assert items[0].reason == "sem_uso" and items[0].modified is None


def test_report_texts(tmp_path):
    assert "vazia" in kb_review.report([], 0, [])
    assert "✅ Nenhum documento" in kb_review.report([], 3, [_use("a", 400)])
    _doc(tmp_path, "equipe/xy.md", 1)  # "|" não vale em nome de arquivo no Windows: só o nome exibido tem
    items = kb_review.review(["equipe:x|y.md"], [], [], lambda s: tmp_path / "equipe" / "xy.md", now=NOW)
    text = kb_review.report(items, 1, [], now=NOW)
    assert "🧹 Revisar a base — 1 de 1" in text and "👥 x\\|y.md" in text
    assert "ainda não registrou nenhum uso" in text and "Nada foi alterado" in text
    recent = kb_review.report(items, 1, [_use("outro", 10)], now=NOW)
    assert "registrado desde" in recent


def test_report_is_cut_and_table_has_everything(tmp_path):
    names = [f"doc{n:02}.md" for n in range(25)]
    for name in names:
        _doc(tmp_path, name, 1)
    items = kb_review.review(names, [], [], lambda s: tmp_path / s, now=NOW)
    text = kb_review.report(items, 25, [], now=NOW)
    assert "E mais 5 documento(s)" in text
    table = kb_review.table(items)
    assert len(table.rows) == 25 and table.columns[1] == "Motivo"


def test_command_in_the_chat(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    out = agent.invoke("/revisar-base")
    assert "Revisar a base" in out and "manual_login.md" in out
    assert agent.invoke("/revisar-base ontem").startswith("Uso:")
    saved = agent.invoke("/revisar-base csv")
    assert "📊 Planilha salva em" in saved
