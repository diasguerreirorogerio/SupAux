"""v0.100.0: loja caiu no RGConnect, colando o aviso ou encaminhando ao bot do Telegram."""
import pytest

import core.agent as agent_mod
from core import remote_access, store_down, telegram_bot
from core.config import PERSONAL_FIELDS, AppSettings
from core.notes import NoteBook
from tests.test_v093 import ENV, NOW, FakeTelegram, _msg

ONE = "⚠️ caixa01 (Padaria Centro) está offline há 12 min"
MANY = "⚠️ 3 máquinas da rede Mercado Sol estão offline há 11 min: caixa01, caixa02 e gerencia"
WHOLE = ("🔴 A rede Loja Norte está inteira offline: as 4 máquinas estão sem conexão há 15 min (pdv1, pdv2, pdv3 e "
         "mais 1). Pode ser queda de internet ou de energia no local.")
HTML = "⚠️ <b>caixa01</b> (Padaria Centro) está offline há 12 min"


def test_parse_the_three_rgconnect_formats():
    one = store_down.parse(ONE)
    assert (one.network, one.machines, one.minutes, one.whole) == ("Padaria Centro", ["caixa01"], 12, False)
    many = store_down.parse(MANY)
    assert many.network == "Mercado Sol" and many.machines == ["caixa01", "caixa02", "gerencia"] and many.total == 3
    whole = store_down.parse(WHOLE)
    assert whole.whole and whole.total == 4 and whole.machines == ["pdv1", "pdv2", "pdv3"] and whole.more == 1
    assert store_down.parse(HTML).machines == ["caixa01"]
    assert store_down.parse("✅ caixa01 (Padaria Centro) voltou a ficar online") is None
    assert store_down.parse("como resolver rejeição 539?") is None


def test_looks_like_alert_only_when_the_message_is_the_alert():
    assert store_down.looks_like_alert(ONE) and store_down.looks_like_alert(WHOLE)
    assert not store_down.looks_like_alert(f"o cliente mandou isto: {ONE}, o que faço?")


def test_network_note_is_not_a_machine():
    texts = ["rgconnect: caixa01", "rede rgconnect: Padaria Centro"]
    assert remote_access.machines_in(texts, "rgconnect.internal") == ["caixa01.rgconnect.internal"]


@pytest.fixture
def book(tmp_path):
    book = NoteBook(tmp_path / "notas", author="ana")
    book.add("Padaria Silva | rede rgconnect: Padaria Centro")
    book.add("Mercado Sol Ltda | rgconnect: caixa02, gerencia")
    book.add("Loja Norte | certificado: vence 01/01/2027")
    return book


def test_find_client(book):
    assert store_down.find_client(store_down.parse(ONE), book, "rgconnect.internal") == \
        ("Padaria Silva", "nota `rede rgconnect: Padaria Centro`")
    assert store_down.find_client(store_down.parse(MANY), book, "rgconnect.internal")[0] == "Mercado Sol Ltda"
    assert store_down.find_client(store_down.parse(WHOLE), book)[0] == "Loja Norte"
    unknown = store_down.parse("⚠️ pc1 (Filial Desconhecida) está offline há 10 min")
    assert store_down.find_client(unknown, book) == ("", "")


def test_reply(book):
    alert = store_down.parse(WHOLE)
    text = store_down.reply(alert, "Loja Norte", "nome do cliente no nome da rede", store_down.last_notes(book, "Loja Norte"))
    assert text.startswith("🔴 **Loja fora do ar: Loja Norte**") and "internet ou energia" in text
    assert "`/acessar Loja Norte`" in text and "certificado: vence 01/01/2027" in text
    missing = store_down.reply(store_down.parse(ONE), "", "")
    assert "`/nota <cliente> | rede rgconnect: Padaria Centro`" in missing


def test_paste_in_chat_opens_the_attendance(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/nota Padaria Silva | rede rgconnect: Padaria Centro")
    reply = agent.invoke(ONE)
    assert reply.startswith("🔴 **Loja fora do ar: Padaria Silva**")
    assert "Não reconheci" in agent.invoke("/loja-caiu qualquer coisa")
    assert "Padaria Silva" in agent.invoke("/loja-caiu " + ONE)


def test_telegram_forward_opens_a_new_conversation(workdir, no_openai_key):
    settings = AppSettings(save_history=True, telegram_store_down=True, phone_telegram_chat="111111")
    agent = agent_mod.build_agent(settings)
    agent.invoke("/nota Padaria Silva | rede rgconnect: Padaria Centro")
    current = agent._history_file
    fake = FakeTelegram([_msg(1, 111111, ONE, forward_date=NOW), _msg(2, 111111, "/sql select 1"),
                         _msg(3, 222222, ONE)])
    problem = telegram_bot.poll(agent.telegram, settings, agent.telegram_answer, env=ENV, opener=fake, now=NOW,
                                on_alert=agent.telegram_store_down)
    assert problem == ""
    texts = [m["text"] for m in fake.sent]
    assert texts[0].startswith("Atendimento aberto no SupAux para Padaria Silva")
    assert texts[1] == telegram_bot.ONLY_ALERTS  # nenhum comando roda; perguntas desligadas
    assert "não está autorizada" in texts[2]
    notices = agent._telegram_notices
    assert len(notices) == 1 and "Loja fora do ar: Padaria Silva" in notices[0] and "/continuar" in notices[0]
    assert agent._history_file == current  # a conversa aberta não mudou
    saved = sorted((workdir / "data" / "conversas").glob("*.md"))
    assert any("Loja fora do ar no RGConnect: Padaria Silva" in p.read_text(encoding="utf-8") for p in saved)


def test_telegram_alerts_off_by_default(tmp_path):
    called = []
    fake = FakeTelegram([_msg(1, 111111, ONE)])
    settings = AppSettings(phone_telegram_chat="111111")
    telegram_bot.poll(telegram_bot.State(tmp_path / "s.json"), settings, lambda q: "x", env=ENV, opener=fake,
                      now=NOW, on_alert=called.append)
    assert fake.sent == [] and called == []
    assert "telegram_store_down" in PERSONAL_FIELDS


def test_questions_still_work_with_alerts_on(tmp_path):
    fake = FakeTelegram([_msg(1, 111111, "como trocar o certificado?"), _msg(2, 111111, ONE)])
    settings = AppSettings(phone_telegram_chat="111111", telegram_questions=True, telegram_store_down=True)
    telegram_bot.poll(telegram_bot.State(tmp_path / "s.json"), settings, lambda q: "resposta da base", env=ENV,
                      opener=fake, now=NOW, on_alert=lambda t: "aberto")
    assert [m["text"] for m in fake.sent] == ["resposta da base", "aberto"]


def test_status_mentions_alerts():
    text = telegram_bot.status(telegram_bot.State(), AppSettings(phone_telegram_chat="111111", telegram_store_down=True),
                               env=ENV)
    assert "avisos do RGConnect" in text and "111111" in text


def test_monitors_bring_the_notice_to_the_chat(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent._telegram_notices.append("🔴 aviso")
    assert "🔴 aviso" in agent.run_due_monitors()
    assert agent._telegram_notices == []
