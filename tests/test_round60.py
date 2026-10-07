"""Rodada 60: atualização automática assinada (publicar no servidor, conferir, baixar, instalar)."""
import hashlib
import http.server
import json
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from core import license as lic
from core import updater

ROOT = Path(__file__).resolve().parents[1]
KEYS = lic.generate_keys()
OTHER = lic.generate_keys()


def make_zip(path: Path, files: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return path


def manifest_for(zip_path: Path, version="9.1.0", key=KEYS[0], **over) -> dict:
    data = {"tipo": "atualizacao", "versao": version, "arquivo": zip_path.name,
            "sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
            "tamanho": zip_path.stat().st_size, "notas": "Correções importantes.", "publicada": "2026-10-07T10:00:00"}
    data.update(over)
    return lic.sign(data, key)


class FileServer:
    """Servidor HTTP de verdade (biblioteca padrão): /v1/atualizacao e /v1/atualizacao/<arquivo>."""

    def __init__(self, root: Path):
        server = self
        self.manifest = None

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/v1/atualizacao":
                    body = json.dumps(server.manifest).encode() if server.manifest else None
                else:
                    name = self.path.removeprefix("/v1/atualizacao/")
                    target = root / name
                    body = target.read_bytes() if "/" not in name and target.is_file() else None
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def published(tmp_path):
    web = tmp_path / "web"
    zip_path = make_zip(web / "SupAux-9.1.0-windows.zip", {"SupAux/SupAux.exe": "novo"})
    server = FileServer(web)
    yield server, web, zip_path
    server.stop()


def write_manifest(server, manifest: dict):
    server.manifest = manifest


# --------------------------------------- manifesto --------------------------------------- #
def test_manifest_must_be_signed_by_our_key(tmp_path):
    zip_path = make_zip(tmp_path / "SupAux-9.1.0-windows.zip", {"a": "b"})
    good = manifest_for(zip_path)
    assert updater.parse_manifest(good, KEYS[1]).version == "9.1.0"
    with pytest.raises(updater.UpdateError, match="assinatura"):
        updater.parse_manifest(manifest_for(zip_path, key=OTHER[0]), KEYS[1])
    tampered = json.loads(json.dumps(good))
    tampered["dados"]["sha256"] = "0" * 64
    with pytest.raises(updater.UpdateError, match="assinatura"):
        updater.parse_manifest(tampered, KEYS[1])
    license_file = lic.issue(KEYS[0], "Cliente", "equipe", 2, lic.date(2030, 1, 1))
    with pytest.raises(updater.UpdateError, match="não é um anúncio"):
        updater.parse_manifest(license_file, KEYS[1])  # licença assinada não vira atualização


@pytest.mark.parametrize("over", [{"arquivo": "../../SupAux.exe"}, {"arquivo": "SupAux-9.1.0-windows.exe"},
                                  {"sha256": "xyz"}, {"tamanho": 0}, {"versao": "nova"}])
def test_manifest_rejects_bad_fields(tmp_path, over):
    zip_path = make_zip(tmp_path / "SupAux-9.1.0-windows.zip", {"a": "b"})
    with pytest.raises(updater.UpdateError):
        updater.parse_manifest(manifest_for(zip_path, **over), KEYS[1])


# ------------------------------------ consulta e download ------------------------------------ #
def test_check_and_download_verify_everything(published, tmp_path):
    server, web, zip_path = published
    with pytest.raises(updater.UpdateError):
        updater.check("", KEYS[1], "1.0.0")
    assert updater.check(server.url, KEYS[1], "1.0.0") is None  # 404: nada publicado ainda
    write_manifest(server, manifest_for(zip_path))
    assert updater.check(server.url, KEYS[1], "9.1.0") is None  # já em dia
    update = updater.check(server.url, KEYS[1], "0.57.0")
    assert update.version == "9.1.0" and "Correções importantes." in update.describe()
    folder = tmp_path / "data" / "atualizacoes"
    got = updater.download(update, server.url, folder)
    assert got.read_bytes() == zip_path.read_bytes()
    assert updater.download(update, server.url, folder) == got  # já conferido: não baixa de novo


def test_swapped_file_is_refused_and_deleted(published, tmp_path):
    server, web, zip_path = published
    write_manifest(server, manifest_for(zip_path))
    update = updater.check(server.url, KEYS[1], "0.57.0")
    zip_path.write_bytes(zip_path.read_bytes()[:-1] + b"X")  # alguém trocou o arquivo no servidor
    folder = tmp_path / "baixados"
    with pytest.raises(updater.UpdateError, match="não confere"):
        updater.download(update, server.url, folder)
    assert not list(folder.iterdir())  # nada de arquivo suspeito sobrando


def test_command_and_ready_flow(published, tmp_path):
    server, web, zip_path = published
    folder = tmp_path / "data" / "atualizacoes"
    assert "versão mais recente" in updater.command("", server.url, KEYS[1], "9.9.9", True, folder)
    write_manifest(server, manifest_for(zip_path))
    dev = updater.command("", server.url, KEYS[1], "0.57.0", False, folder)
    assert "Há uma versão nova" in dev and "programa instalado" in dev and not folder.exists()
    out = updater.command("", server.url, KEYS[1], "0.57.0", True, folder)
    assert "baixada e conferida" in out and "Instalar atualização e reiniciar" in out
    info = updater.ready_update("0.57.0", folder)
    assert info["versao"] == "9.1.0" and Path(info["arquivo"]).exists()
    assert updater.ready_update("9.1.0", folder) is None  # já instalada
    Path(info["arquivo"]).write_bytes(b"trocado")
    assert updater.ready_update("0.57.0", folder) is None  # mexeram no arquivo depois de conferido
    cmd = updater.install_command(info, tmp_path, 1234, folder)
    assert cmd[:2] == ["powershell.exe", "-NoProfile"] and "-ProcessId" in cmd and "1234" in cmd
    script = (folder / updater.SCRIPT_FILE).read_text(encoding="utf-8-sig")
    assert '$keep = @("data", ".env")' in script and "pronta.json" in script


def test_startup_notice_once_a_day_and_quiet_on_errors(published, tmp_path):
    server, web, zip_path = published
    folder = tmp_path / "upd"
    assert updater.startup_notice("0.57.0", server.url, KEYS[1], False, folder, "2026-10-07") == ""  # dev
    assert updater.startup_notice("0.57.0", "http://127.0.0.1:9", KEYS[1], True, folder, "2026-10-07") == ""
    write_manifest(server, manifest_for(zip_path))
    first = updater.startup_notice("0.57.0", server.url, KEYS[1], True, tmp_path / "u2", "2026-10-07")
    assert "Há uma versão nova" in first and "/atualizar" in first
    assert updater.startup_notice("0.57.0", server.url, KEYS[1], True, tmp_path / "u2", "2026-10-07") == ""
    assert updater.startup_notice("0.57.0", server.url, KEYS[1], True, tmp_path / "u2", "2026-10-08") != ""


def test_agent_command_and_docs(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "/atualizar" in agent.command_names()
    monkeypatch.setattr(agent_mod.HybridAgent, "_update_source", staticmethod(lambda: ("", "", False)))
    assert "indisponível" in agent.invoke("/atualizar")
    tray = (ROOT / "gui" / "tray_app.py").read_text(encoding="utf-8")
    assert "Instalar atualização" in tray and "updater.ready_update(APP_VERSION)" in tray
    for doc in ("README.md", "docs/manual/index.html", "CHANGELOG.md"):
        assert "/atualizar" in (ROOT / doc).read_text(encoding="utf-8"), doc
    server_doc = (ROOT / "servidor_licencas" / "README.md").read_text(encoding="utf-8")
    assert "python -m servidor_licencas publicar SupAux-" in server_doc and "LICENCAS_PASTA_ATUALIZACOES" in server_doc


# ---------------------------------- servidor de licenças ---------------------------------- #
def test_server_publish_and_endpoints(tmp_path):
    pytest.importorskip("fastapi")
    httpx = pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from servidor_licencas import updates
    from servidor_licencas.__main__ import run_publish
    from servidor_licencas.app import create_app
    from servidor_licencas.store import Store

    folder = tmp_path / "atualizacoes"
    build = make_zip(tmp_path / "build" / "SupAux-9.1.0-windows.zip", {"SupAux/SupAux.exe": "x"})
    with pytest.raises(updates.PublishError, match="SupAux-X.Y.Z"):
        updates.publish(tmp_path / "outro.zip", folder, KEYS[0])
    env = {"LICENCAS_CHAVE_PRIVADA": KEYS[0], "LICENCAS_PASTA_ATUALIZACOES": str(folder)}
    assert run_publish([str(build), "--notas", "Novidades"], env) == 0
    data = updates.current(folder)["dados"]
    assert data["versao"] == "9.1.0" and data["notas"] == "Novidades" and (folder / build.name).exists()
    assert run_publish([str(build)], env) == 1  # mesma versão: recusa
    older = make_zip(tmp_path / "build" / "SupAux-9.0.0-windows.zip", {"SupAux/SupAux.exe": "y"})
    assert run_publish([str(older)], env) == 1
    assert run_publish([str(older), "--forcar"], env) == 0 and updates.current(folder)["dados"]["versao"] == "9.0.0"
    assert run_publish([str(build)], {"LICENCAS_PASTA_ATUALIZACOES": str(folder)}) == 1  # sem chave

    store = Store(tmp_path / "l.db")
    try:
        empty = TestClient(create_app(store, KEYS[0], "t", updates_dir=tmp_path / "vazia"))
        assert empty.get("/v1/atualizacao").status_code == 404
        client = TestClient(create_app(store, KEYS[0], "t", updates_dir=folder))
        manifest = client.get("/v1/atualizacao").json()
        assert updater.parse_manifest(manifest, KEYS[1]).version == "9.0.0"
        ok = client.get("/v1/atualizacao/SupAux-9.0.0-windows.zip")
        assert ok.status_code == 200 and ok.content == older.read_bytes()
        assert client.get("/v1/atualizacao/SupAux-9.1.0-windows.zip").status_code == 404  # não é o atual
        assert client.get("/v1/atualizacao/..%2Fl.db").status_code == 404
    finally:
        store.close()
    del httpx


# ------------------------- instalação de verdade (PowerShell, Windows) ------------------------- #
def install_tree(tmp_path: Path) -> Path:
    app = tmp_path / "C_SupAux"
    (app / "_internal").mkdir(parents=True)
    (app / "data").mkdir()
    shutil.copy(Path(sys.executable), app / "SupAux.exe")  # um .exe qualquer que abre e fecha
    (app / "_internal" / "velho.txt").write_text("v1", encoding="utf-8")
    (app / "data" / "config.txt").write_text("minhas configuracoes", encoding="utf-8")
    (app / ".env").write_text("SEGREDO=1", encoding="utf-8")
    return app


@pytest.mark.skipif(sys.platform != "win32", reason="o script de instalação é do Windows (PowerShell)")
@pytest.mark.parametrize("broken", [False, True])
def test_real_install_script_on_windows(tmp_path, broken):
    app = install_tree(tmp_path)
    folder = app / "data" / "atualizacoes"
    files = {"SupAux/_internal/velho.txt": "v2", "SupAux/_internal/novo.txt": "novo",
             "SupAux/data/config.txt": "de fabrica", "SupAux/LEIA-ME.txt": "9.1.0"}
    if not broken:
        files["SupAux/SupAux.exe"] = "não é um exe de verdade"
    zip_path = make_zip(folder / "SupAux-9.1.0-windows.zip", files)
    update = updater.Update("9.1.0", zip_path.name, updater.sha256_of(zip_path), zip_path.stat().st_size)
    updater.mark_ready(update, zip_path, folder)
    info = updater.ready_update("0.57.0", folder)
    waiter = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"])
    if not broken:
        # o SupAux "novo" do pacote não é um exe de verdade: o script não deve tentar abri-lo
        (app / "SupAux.exe").unlink()
    done = subprocess.run(updater.install_command(info, app, waiter.pid, folder),
                          capture_output=True, text=True, timeout=180)
    waiter.wait(10)
    log = (folder / "instalacao.log").read_text(encoding="utf-8-sig")
    assert (app / "data" / "config.txt").read_text(encoding="utf-8") == "minhas configuracoes", log
    assert (app / ".env").read_text(encoding="utf-8") == "SEGREDO=1"
    if broken:
        assert "ERRO" in log and "SupAux.exe" in log, log
        assert (app / "_internal" / "velho.txt").read_text(encoding="utf-8") == "v1"  # nada mudou
        assert (folder / "pronta.json").exists()
        return
    assert "Instalada a versão 9.1.0" in log, log + done.stderr
    assert (app / "_internal" / "velho.txt").read_text(encoding="utf-8") == "v2"
    assert (app / "_internal" / "novo.txt").exists() and (app / "LEIA-ME.txt").exists()
    backups = list(folder.glob("anterior-*"))
    assert len(backups) == 1 and (backups[0] / "_internal" / "velho.txt").read_text(encoding="utf-8") == "v1"
    assert not (folder / "pronta.json").exists() and not zip_path.exists()
