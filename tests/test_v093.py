"""v0.93.0: perguntas pelo Telegram, respondidas só com a base de conhecimento."""
import io
import json
import time

import pytest

import core.agent as agent_mod
from core import telegram_bot
from core.config import PERSONAL_FIELDS, AppSettings

ENV = {"SUPAUX_TELEGRAM_TOKEN": "123:SEGREDO"}
NOW = 1_800_000_000.0


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


class FakeTelegram:
    """Faz o papel da API do Telegram: devolve as mensagens e guarda o que foi enviado."""

    def __init__(self, updates=None, fail=None):
        self.updates = list(updates or [])
        self.sent, self.offsets, self.fail = [], [], fail

    def __call__(self, request, timeout=None):
        if self.fail:
            raise self.fail
        payload = json.loads(request.data.decode("utf-8"))
        assert "123:SEGREDO" in request.full_url
        if request.full_url.endswith("/getUpdates"):
            self.offsets.append(payload.get("offset", 0))
            pending = [u for u in self.updates if u["update_id"] >= payload.get("offset", 0)]
            body = {"ok": True, "result": pending[:payload.get("limit", 100)]}
        else:
            self.sent.append(payload)
            body = {"ok": True, "result": {}}
        return io.BytesIO(json.dumps(body).encode("utf-8"))


def _msg(update_id, chat, text, date=NOW, **extra):
    message = {"message_id": update_id * 10, "chat": {"id": chat}, "date": date, **extra}
    if text is not None:
        message["text"] = text
    return {"update_id": update_id, "message": message}


def _settings(**kw):
    base = dict(telegram_questions=True, phone_telegram_chat="111111", mask_personal_data=True)
    base.update(kw)
    return AppSettings(**base)


def _poll(tmp_path, updates, settings=None, answer=None, state=None, **kw):
    api = FakeTelegram(updates, **kw)
    state = state or telegram_bot.State(tmp_path / "tg.json")
    asked = []

    def default(question):
        asked.append(question)
        return f"resposta para: {question}"

    problem = telegram_bot.poll(state, settings or _settings(), answer or default, env=ENV, opener=api, now=NOW)
    return api, state, asked, problem


# ------------------------------ autorização --------------------------------- #
def test_allowed_chats():
    assert telegram_bot.allowed_chats(_settings()) == {"111111"}
    assert telegram_bot.allowed_chats(_settings(telegram_allowed_chats="222222; -100333 lixo")) == {"222222", "-100333"}
    assert telegram_bot.allowed_chats(_settings(phone_telegram_chat="@canal")) == set()


def test_personal_fields():
    assert {"telegram_questions", "telegram_allowed_chats"} <= PERSONAL_FIELDS


def test_off_or_without_token_does_nothing(tmp_path):
    api = FakeTelegram([_msg(1, 111111, "oi")])
    assert telegram_bot.poll(telegram_bot.State(tmp_path / "a"), _settings(telegram_questions=False),
                             lambda q: "x", env=ENV, opener=api) == ""
    assert "token" in telegram_bot.poll(telegram_bot.State(tmp_path / "b"), _settings(), lambda q: "x",
                                        env={}, opener=api)
    assert api.offsets == [] and api.sent == []


# --------------------------------- respostas -------------------------------- #
def test_answers_authorized_question_and_saves_offset(tmp_path):
    api, state, asked, problem = _poll(tmp_path, [_msg(5, 111111, "como resolver rejeição 539?")])
    assert problem == "" and asked == ["como resolver rejeição 539?"]
    assert api.sent[0]["chat_id"] == "111111" and "resposta para" in api.sent[0]["text"]
    assert api.sent[0]["reply_parameters"]["message_id"] == 50
    saved = json.loads((tmp_path / "tg.json").read_text(encoding="utf-8"))
    assert saved == {"offset": 6, "respondidas": 1}
    # na rodada seguinte, pede a partir do 6 e não responde de novo
    api2, _, asked2, _ = _poll(tmp_path, [_msg(5, 111111, "como resolver rejeição 539?")],
                               state=telegram_bot.State(tmp_path / "tg.json"))
    assert api2.offsets == [6] and asked2 == [] and api2.sent == []


def test_unauthorized_chat_gets_its_id_once_and_no_answer(tmp_path):
    api, state, asked, _ = _poll(tmp_path, [_msg(1, 999999, "me passa o banco"), _msg(2, 999999, "de novo")])
    assert asked == []
    assert len(api.sent) == 1 and "não está autorizada" in api.sent[0]["text"] and "999999" in api.sent[0]["text"]


@pytest.mark.parametrize("text", ["/sql SELECT * FROM clientes", "/nota Padaria | x", "/lembrar 10m oi",
                                  "/sql@SupAuxBot delete from x", "/encerrar"])
def test_commands_never_run(tmp_path, text):
    api, state, asked, _ = _poll(tmp_path, [_msg(1, 111111, text)])
    assert asked == []
    assert api.sent[0]["text"] == telegram_bot.NO_COMMANDS


def test_start_shows_help_and_photo_asks_for_text(tmp_path):
    api, _, asked, _ = _poll(tmp_path, [_msg(1, 111111, "/start"), _msg(2, 111111, None, photo=[{"file_id": "x"}])])
    assert asked == []
    assert api.sent[0]["text"] == telegram_bot.HELP and api.sent[1]["text"] == telegram_bot.TEXT_ONLY


def test_first_run_skips_old_messages(tmp_path):
    api, state, asked, _ = _poll(tmp_path, [_msg(1, 111111, "velha", date=NOW - 3600), _msg(2, 111111, "nova")])
    assert asked == ["nova"] and state.offset == 3


def test_limit_per_round_leaves_the_rest(tmp_path):
    updates = [_msg(i, 111111, f"pergunta {i}") for i in range(1, 9)]
    api, state, asked, _ = _poll(tmp_path, updates)
    assert len(asked) == telegram_bot.MAX_PER_ROUND and state.offset == telegram_bot.MAX_PER_ROUND + 1
    api2, _, asked2, _ = _poll(tmp_path, updates, state=state)
    assert asked2 == ["pergunta 6", "pergunta 7", "pergunta 8"]


def test_reply_is_masked_and_trimmed(tmp_path):
    api, _, _, _ = _poll(tmp_path, [_msg(1, 111111, "cpf?")],
                         answer=lambda q: "**CPF** do cliente 123.456.789-09 " + "x" * 5000)
    text = api.sent[0]["text"]
    assert "123.456.789-09" not in text and "**" not in text and len(text) <= telegram_bot.MAX_REPLY


def test_answer_failure_is_contained(tmp_path):
    def broken(question):
        raise RuntimeError("quebrou")

    api, _, _, problem = _poll(tmp_path, [_msg(1, 111111, "oi?")], answer=broken)
    assert problem == "" and "Não consegui responder" in api.sent[0]["text"]


def test_network_failure_does_not_leak_token(tmp_path):
    import urllib.error

    _, _, _, problem = _poll(tmp_path, [], fail=urllib.error.URLError("123:SEGREDO recusou"))
    assert "não foi possível ler o Telegram" in problem and "SEGREDO" not in problem


def test_status(tmp_path):
    state = telegram_bot.State(tmp_path / "tg.json")
    assert "desligadas" in telegram_bot.status(state, _settings(telegram_questions=False), env=ENV)
    text = telegram_bot.status(state, _settings(), env=ENV)
    assert "ligadas" in text and "111111" in text and "Perguntas respondidas: 0" in text
    assert "Falta o token" in telegram_bot.status(state, _settings(), env={})


# ---------------------------------- no app ---------------------------------- #
class _Chunk:
    text, source, page = "# Rejeição 539\n\nDuplicidade de NF-e: consulte a chave na SEFAZ e reenvie.", "rejeicao539.md", None


class _Result:
    chunk, score, method = _Chunk(), 1.0, "palavras-chave"

    def citation(self):
        return "rejeicao539.md"


def test_agent_answer_uses_only_the_base(workdir, no_openai_key, monkeypatch):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    monkeypatch.setattr(agent.kb, "search", lambda q, k=4: [_Result()])
    monkeypatch.setattr(agent, "_handle_command", lambda text: pytest.fail("comando não pode rodar"))
    monkeypatch.setattr(agent, "_past_answers", lambda *a, **k: pytest.fail("conversas não podem ser lidas"))
    before = list(agent.transcript)
    answer = agent.telegram_answer("rejeição 539 duplicidade")
    assert agent.transcript == before  # não entra na conversa da tela
    assert answer.startswith("Encontrei isto na base") and "[1] rejeicao539.md" in answer and "reenvie" in answer


def test_agent_answer_without_results(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Não encontrei nada" in agent.telegram_answer("zzqx inexistente palavra")


def test_agent_with_llm_gets_no_tools(workdir, no_openai_key, monkeypatch):
    agent = agent_mod.build_agent(AppSettings(save_history=False))

    calls = []

    class FakeLLM:
        def invoke(self, messages):
            calls.append(messages)

            class Message:
                content = "Consulte a chave na SEFAZ e reenvie [1]."
                usage_metadata = None
                response_metadata = {}
            return Message()

    monkeypatch.setattr(agent.kb, "search", lambda q, k=4: [_Result()])
    monkeypatch.setattr(agent_mod.HybridAgent, "llm_available", property(lambda self: True))
    agent._llm = FakeLLM()
    monkeypatch.setattr(agent, "_license", lambda: type("S", (), {"allowed": True})())
    answer = agent.telegram_answer("rejeição 539 com CPF 123.456.789-09")
    assert answer.startswith("Consulte a chave") and "Fontes:\n[1] rejeicao539.md" in answer
    system, human = calls[0]
    assert "SOMENTE os trechos" in system.content
    assert "123.456.789-09" not in human.content  # mascarado antes de ir para a IA


def test_agent_monitor_cycle_polls_telegram(workdir, no_openai_key, monkeypatch):
    agent = agent_mod.build_agent(_settings())
    seen = []
    monkeypatch.setattr(telegram_bot, "poll", lambda state, settings, answer, **kw: seen.append(answer) or "")
    assert agent.run_due_monitors() == []
    assert seen and seen[0] == agent.telegram_answer
    assert "/telegram" in agent.command_names()
    assert "ligadas" in agent.invoke("/telegram")


def test_settings_dialog_telegram(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(telegram_questions=True, telegram_allowed_chats="1234 5678"))
    try:
        result = dialog.result_settings()
        assert result.telegram_questions is True and result.telegram_allowed_chats == "1234, 5678"
        dialog.telegram_questions.setChecked(False)
        assert dialog.result_settings().telegram_questions is False
    finally:
        dialog.deleteLater()


def test_time_is_not_needed_for_regular_runs(tmp_path):
    """Depois da primeira leitura, mensagens antigas ainda pendentes são respondidas."""
    state = telegram_bot.State(tmp_path / "tg.json")
    state.loaded, state.offset = True, 10
    api, _, asked, _ = _poll(tmp_path, [_msg(10, 111111, "antiga", date=time.time() - 86400)], state=state)
    assert asked == ["antiga"]
