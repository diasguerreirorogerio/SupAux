"""v0.80.0: /cliente mostra os assuntos (etiquetas) recorrentes do cliente."""
from datetime import datetime, timedelta

from core.config import AppSettings


def agent_for(**kw):
    from core.agent import HybridAgent

    return HybridAgent(AppSettings(**kw))


def _conv(folder, stem, *user_msgs):
    folder.mkdir(parents=True, exist_ok=True)
    start = datetime.strptime(stem, "%Y-%m-%d_%H%M%S")
    body = "".join(f"### Usuário — {start + timedelta(minutes=i):%d/%m/%Y %H:%M:%S}\n\n{m}\n\n"
                   for i, m in enumerate(user_msgs))
    (folder / f"{stem}.md").write_text("# x\n\n" + body, encoding="utf-8")


def test_client_report_without_notes(workdir, no_openai_key):
    out = agent_for().invoke("/cliente Padaria Sol")
    assert "Nenhuma nota para **Padaria Sol**" in out


def test_client_report_shows_recurring_tags(workdir, no_openai_key):
    from core import notes

    notes.NoteBook(workdir / "data" / "notas").add("Padaria Sol | contrato novo", datetime.now())
    folder = workdir / "data" / "conversas"
    _conv(folder, "2026-11-10_090000", "a padaria sol com erro de nota", "/etiqueta nf-e urgente")
    _conv(folder, "2026-11-12_090000", "padaria sol de novo na nota", "/etiqueta nf-e")
    _conv(folder, "2026-11-13_090000", "mercado lua sem relação", "/etiqueta impressora")
    out = agent_for().invoke("/cliente Padaria Sol")
    assert "Assuntos recorrentes deste cliente" in out and "nf-e (2)" in out and "urgente (1)" in out
    assert "impressora" not in out.split("Assuntos recorrentes")[1].split("\n")[0]


def test_client_tags_helper_empty(workdir, no_openai_key):
    assert agent_for()._client_tags("Qualquer") == []


def test_client_report_without_tags_has_no_section(workdir, no_openai_key):
    from core import notes

    notes.NoteBook(workdir / "data" / "notas").add("Padaria Sol | só uma nota", datetime.now())
    out = agent_for().invoke("/cliente Padaria Sol")
    assert "Assuntos recorrentes" not in out and "só uma nota" in out
