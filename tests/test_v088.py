"""v0.88.0: ditado por voz (🎤) — transcrição pela IA ou local, e o motivo quando não dá."""
import pytest

from core import dictation
from core.config import AppSettings


class _Resp:
    def __init__(self, text):
        self.text = text


class _FakeClient:
    calls = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.audio = self
        self.transcriptions = self

    def create(self, model, file, language):
        _FakeClient.calls.append((self.kwargs, model, file.read(), language))
        return _Resp("  o cliente não consegue   emitir a nota  ")


class _Segment:
    def __init__(self, text):
        self.text = text


class _FakeLocal:
    built = 0

    def __init__(self, name, device, compute_type):
        _FakeLocal.built += 1
        self.name = name

    def transcribe(self, path, language):
        return iter([_Segment(" erro 1045"), _Segment(" no caixa ")]), None


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "fala.wav"
    path.write_bytes(b"RIFF....WAVEfake")
    return path


def test_mode_prefers_local_then_ai_then_explains(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-teste")
    s = AppSettings(dictation_local_model="small")
    assert dictation.mode(s, online=False, local_ok=True)[0] == "local"
    assert dictation.mode(s, online=True, local_ok=False)[0] == "ia"
    chosen, why = dictation.mode(s, online=False, local_ok=False)
    assert chosen == "" and "faster-whisper" in why
    assert dictation.mode(AppSettings(), online=True, local_ok=False)[0] == "ia"
    chosen, why = dictation.mode(AppSettings(), online=False, local_ok=True)
    assert chosen == "" and "sem conexão" in why  # sem modelo local escolhido, o pacote não basta
    chosen, why = dictation.mode(AppSettings(dictation_enabled=False), online=True)
    assert chosen == "" and "desligado" in why


def test_mode_without_ai_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    chosen, why = dictation.mode(AppSettings(), online=True, local_ok=False)
    assert chosen == "" and "não está configurada" in why


def test_transcribe_with_openai(monkeypatch, audio):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-teste")
    _FakeClient.calls.clear()
    text = dictation.transcribe(audio, AppSettings(), online=True, client_factory=_FakeClient, local_ok=False)
    assert text == "o cliente não consegue emitir a nota"
    kwargs, model, data, language = _FakeClient.calls[0]
    assert model == "whisper-1" and data.startswith(b"RIFF") and language == "pt"
    assert kwargs == {"api_key": "sk-teste"}


def test_transcribe_with_compatible_server(monkeypatch, audio):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    _FakeClient.calls.clear()
    s = AppSettings(llm_provider="compativel", llm_base_url="http://ia.local:8000/v1/", dictation_model="whisper-large")
    dictation.transcribe(audio, s, online=True, client_factory=_FakeClient, local_ok=False)
    kwargs, model, _, _ = _FakeClient.calls[0]
    assert kwargs["base_url"] == "http://ia.local:8000/v1" and model == "whisper-large"


def test_server_without_transcription_explains(monkeypatch, audio):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-teste")

    class NotFound(Exception):
        status_code = 404

    class Broken(_FakeClient):
        def create(self, **kwargs):
            raise NotFound("not found")

    with pytest.raises(dictation.DictationError, match="/audio/transcriptions"):
        dictation.transcribe(audio, AppSettings(), online=True, client_factory=Broken, local_ok=False)


def test_transcribe_locally_reuses_the_model(audio):
    _FakeLocal.built = 0
    s = AppSettings(dictation_local_model="small")
    for _ in range(2):
        assert dictation.transcribe(audio, s, online=False, model_factory=_FakeLocal,
                                    local_ok=True) == "erro 1045 no caixa"
    assert _FakeLocal.built == 1


def test_empty_transcription_and_offline(monkeypatch, audio):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-teste")

    class Silent(_FakeClient):
        def create(self, **kwargs):
            return _Resp("   ")

    with pytest.raises(dictation.DictationError, match="Não entendi"):
        dictation.transcribe(audio, AppSettings(), online=True, client_factory=Silent, local_ok=False)
    with pytest.raises(dictation.DictationError, match="Não dá para ditar"):
        dictation.transcribe(audio, AppSettings(), online=False, client_factory=_FakeClient, local_ok=False)


def test_chat_window_mic_button_explains_when_offline(qapp, monkeypatch):
    from gui.chat_window import ChatWindow

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    class Agent:
        settings = AppSettings()

        def invoke(self, text, images=None):
            return "ok"

    win = ChatWindow(Agent())
    try:
        win._online = False
        win.toggle_dictation()
        assert not win.voice.recording
        assert "Não dá para ditar" in win._bubbles[-1].raw_text
        win._on_dictation_done("texto ditado", "")
        assert win.input.toPlainText() == "texto ditado"
        win._on_dictation_done("mais um trecho", "")
        assert win.input.toPlainText() == "texto ditado mais um trecho"
        win._on_dictation_done("", "falhou o áudio")
        assert "falhou o áudio" in win._bubbles[-1].raw_text and win.mic_btn.isEnabled()
    finally:
        win.shutdown()
        win.deleteLater()


def test_dictation_job_deletes_the_audio(qapp, monkeypatch, audio):
    from gui.chat_window import DictationJob

    monkeypatch.setattr(dictation, "transcribe", lambda path, settings, online: "olá")
    results = []
    job = DictationJob(str(audio), AppSettings(), True)
    job.done.connect(lambda text, error: results.append((text, error)))
    job.run()  # roda na própria thread do teste
    assert results == [("olá", "")] and not audio.exists()


def test_voice_recorder_without_microphone_explains(qapp, monkeypatch):
    from gui import voice_recorder

    monkeypatch.setattr(voice_recorder, "availability", lambda: (False, "nenhum microfone encontrado"))
    rec = voice_recorder.VoiceRecorder()
    errors = []
    rec.failed.connect(errors.append)
    assert rec.start() is False and not rec.recording
    assert errors == ["Não dá para gravar a voz: nenhum microfone encontrado."]
    rec.cancel()  # sem gravação em andamento, não faz nada


def test_voice_recorder_formats_are_ones_the_transcription_accepts(qapp):
    from gui import voice_recorder

    m = voice_recorder._multimedia()
    chosen = voice_recorder.choose_format(m) if m else None
    assert chosen is None or chosen[2] in (".wav", ".m4a", ".mp3")
    ok, why = voice_recorder.availability()
    assert ok or why
