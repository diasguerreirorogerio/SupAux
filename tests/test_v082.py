"""v0.82.0: bloco "Destaques" no /relatorio (o que mudou e merece atenção, em frases curtas)."""
from collections import Counter
from datetime import datetime, timedelta

from core import report
from core.config import AppSettings


def _nums(atend, media=None, positivas=None):
    return {"atendimentos": atend, "media": media, "positivas": positivas}


# ----------------------------- regras isoladas (função pura) ----------------------------- #
def test_volume_up_and_down():
    up = report.highlights(_nums(10), _nums(6), Counter())
    assert up == ["📈 O volume de atendimentos subiu 67% (6 → 10)."]
    down = report.highlights(_nums(5), _nums(10), Counter())
    assert down == ["📉 O volume de atendimentos caiu 50% (10 → 5)."]


def test_small_volume_changes_are_not_news():
    assert report.highlights(_nums(11), _nums(10), Counter()) == []  # +10%
    assert report.highlights(_nums(3), _nums(1), Counter()) == []  # amostra pequena (max < 4)
    assert report.highlights(_nums(4), _nums(0), Counter()) == []  # sem período anterior para comparar


def test_average_time_change():
    out = report.highlights(_nums(5, media=20 * 60), _nums(5, media=14 * 60), Counter())
    assert out == ["⏱ O tempo médio por atendimento subiu 6 min (14 min → 20 min)."]
    out = report.highlights(_nums(5, media=10 * 60), _nums(5, media=14 * 60), Counter())
    assert "caiu 4 min" in out[0]
    assert report.highlights(_nums(5, media=15 * 60), _nums(5, media=14 * 60), Counter()) == []  # só 1 min


def test_dominant_tag():
    out = report.highlights(_nums(10), None, Counter({"nf-e": 5, "urgente": 2}))
    assert out == ["🏷 **nf-e** está em 50% dos atendimentos (5 de 10): vale um documento ou um roteiro "
                   "para esse assunto."]
    assert report.highlights(_nums(10), None, Counter({"nf-e": 3})) == []  # 30%: abaixo do limite
    assert report.highlights(_nums(3), None, Counter({"nf-e": 3})) == []  # poucos atendimentos


def test_goal_only_when_most_miss_it():
    out = report.highlights(_nums(10), None, Counter(), goal_minutes=20, inside_goal=(4, 10))
    assert out == ["🎯 Só 40% dos atendimentos ficaram dentro da meta de 20 min."]
    assert report.highlights(_nums(10), None, Counter(), goal_minutes=20, inside_goal=(8, 10)) == []
    assert report.highlights(_nums(10), None, Counter(), goal_minutes=0, inside_goal=(1, 10)) == []  # sem meta


def test_negative_ratings():
    out = report.highlights(_nums(10), None, Counter(), bad=4, total_rated=10)
    assert out == ["👎 40% das avaliações foram negativas: veja `/feedback` e `/lacunas`."]
    assert report.highlights(_nums(10), None, Counter(), bad=1, total_rated=10) == []
    assert report.highlights(_nums(10), None, Counter(), bad=3, total_rated=4) == []  # poucas avaliações


def test_quiet_period_has_no_highlights():
    assert report.highlights(_nums(0), None, Counter()) == []
    assert report.highlights({}, {}, Counter()) == []


def test_several_highlights_at_once():
    out = report.highlights(_nums(10, media=30 * 60), _nums(5, media=10 * 60), Counter({"nf-e": 6}),
                            goal_minutes=20, inside_goal=(3, 10), bad=5, total_rated=10)
    assert len(out) == 5 and out[0].startswith("📈") and out[-1].startswith("👎")


# ------------------------------------ relatório completo ------------------------------------ #
def _conv(folder, stem, *msgs, minutes=2):
    folder.mkdir(parents=True, exist_ok=True)
    start = datetime.strptime(stem, "%Y-%m-%d_%H%M%S")
    body = f"### Usuário — {start:%d/%m/%Y %H:%M:%S}\n\n{msgs[0]}\n\n"
    for i, msg in enumerate(msgs[1:], 1):
        body += f"### Usuário — {start + timedelta(minutes=i):%d/%m/%Y %H:%M:%S}\n\n{msg}\n\n"
    body += f"### SupAux — {start + timedelta(minutes=minutes):%d/%m/%Y %H:%M:%S}\n\nok\n\n"
    (folder / f"{stem}.md").write_text("# x\n\n" + body, encoding="utf-8")


def test_monthly_report_includes_highlights(workdir):
    folder = workdir / "data" / "conversas"
    for day in range(1, 7):  # 6 atendimentos em novembro, todos com a etiqueta nf-e
        _conv(folder, f"2026-11-{day:02d}_090000", f"nota {day}", "/etiqueta nf-e", minutes=3)
    _conv(folder, "2026-10-01_090000", "um só em outubro")
    text = report.monthly_report("2026-11", folder)
    assert "**Destaques**" in text
    assert "O volume de atendimentos subiu 500% (1 → 6)" in text
    assert "**nf-e** está em 100% dos atendimentos (6 de 6)" in text


def test_report_without_news_has_no_highlights_block(workdir):
    folder = workdir / "data" / "conversas"
    _conv(folder, "2026-11-01_090000", "uma pergunta qualquer")
    assert "Destaques" not in report.monthly_report("2026-11", folder)


def test_report_command_shows_highlights(workdir, no_openai_key):
    from core.agent import HybridAgent

    folder = workdir / "data" / "conversas"
    for day in range(1, 6):
        _conv(folder, f"{datetime.now():%Y-%m}-{day:02d}_090000", f"pergunta {day}", "/etiqueta urgente")
    out = HybridAgent(AppSettings()).invoke("/relatorio")
    # o próprio /relatorio vira a 6ª conversa do mês (a atual): urgente está em 5 das 6
    assert "**Destaques**" in out and "**urgente** está em 83% dos atendimentos (5 de 6)" in out


def test_tag_counts_helper(workdir):
    folder = workdir / "data" / "conversas"
    _conv(folder, "2026-11-01_090000", "a", "/etiqueta nf-e urgente")
    _conv(folder, "2026-11-02_090000", "b", "/etiqueta nf-e")
    counts, seconds = report.tag_counts(sorted(folder.glob("*.md")))
    assert counts == Counter({"nf-e": 2, "urgente": 1}) and seconds["nf-e"] > 0
    assert report.tag_line(sorted(folder.glob("*.md"))).startswith("**Etiquetas:** nf-e 2")
