"""Rodada 63: atualizar.bat — atualizar a instalação pelo código-fonte sem perder dados."""
import shutil
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import atualizar  # noqa: E402

_APPS: list = []


def config(version):
    return f'APP_NAME = "SupAux"\nAPP_VERSION = "{version}"\n'


def old_install(tmp_path: Path) -> Path:
    app = tmp_path / "SupAux"
    files = {
        "main.py": "print('velho')", "core/config.py": config("0.50.0"), "instalar.bat": "velho",
        "core/removido.py": "módulo que não existe mais na versão nova",
        "minhas_anotacoes.txt": "arquivo do usuário solto na pasta",
        "data/consultas/bloqueios.sql": "-- minha versão editada",
        "data/notas/cliente.json": "{}", ".env": "OPENAI_API_KEY=segredo", ".venv/marca.txt": "venv",
    }
    for name, text in files.items():
        (app / name).parent.mkdir(parents=True, exist_ok=True)
        (app / name).write_text(text, encoding="utf-8")
    (app / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "atualizar.py", app / "scripts" / "atualizar.py")
    return app


def new_zip(tmp_path: Path, version="0.60.0", prefix="SupAux-main/", with_main=True) -> Path:
    path = tmp_path / f"novo-{version}.zip"
    files = {"core/config.py": config(version), "instalar.bat": "novo", "requirements.txt": "",
             "scripts/atualizar.py": (ROOT / "scripts" / "atualizar.py").read_text(encoding="utf-8"),
             "data/consultas/bloqueios.sql": "-- de fábrica", "data/modelos/novo.md": "# exemplo novo",
             ".env.example": "OPENAI_API_KEY="}
    if with_main:
        files["main.py"] = "print('novo')"
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(prefix + name, text)
    return path


@pytest.fixture(autouse=True)
def no_running_app(monkeypatch):
    monkeypatch.setattr(atualizar, "close_running_app", lambda wait_s=15.0: True)


def test_updates_program_and_keeps_user_data(tmp_path, capsys):
    app = old_install(tmp_path)
    assert atualizar.main(["--zip", str(new_zip(tmp_path)), "--sem-dependencias"], install=app) == 0
    out = capsys.readouterr().out
    assert "Versão instalada: 0.50.0 · versão nova: 0.60.0" in out
    assert atualizar.read_version(app) == "0.60.0"
    assert (app / "main.py").read_text(encoding="utf-8") == "print('novo')"
    assert not (app / "SupAux-main").exists()  # a pasta de dentro do ZIP não sobra
    assert not (app / "core" / "removido.py").exists()  # pasta do programa é trocada inteira
    assert (app / "minhas_anotacoes.txt").exists()  # arquivo solto desconhecido: fica onde está
    assert (app / ".env").read_text(encoding="utf-8") == "OPENAI_API_KEY=segredo"
    assert (app / ".venv" / "marca.txt").exists()
    assert (app / "data" / "consultas" / "bloqueios.sql").read_text(encoding="utf-8") == "-- minha versão editada"
    assert (app / "data" / "notas" / "cliente.json").exists()
    assert (app / "data" / "modelos" / "novo.md").exists()  # exemplo novo entra
    backup = next((app / "data" / "atualizacoes").glob("fonte-anterior-*"))
    assert (backup / "main.py").read_text(encoding="utf-8") == "print('velho')"
    assert (backup / "core" / "removido.py").exists() and not (backup / ".env").exists()
    assert "data\\modelos" in out or "data/modelos" in out


def test_zip_without_inner_folder_also_works(tmp_path):
    app = old_install(tmp_path)
    assert atualizar.main(["--zip", str(new_zip(tmp_path, prefix="")), "--sem-dependencias"], install=app) == 0
    assert atualizar.read_version(app) == "0.60.0"


def test_same_version_does_nothing_unless_forced(tmp_path, capsys):
    app = old_install(tmp_path)
    same = new_zip(tmp_path, version="0.50.0")
    assert atualizar.main(["--zip", str(same), "--sem-dependencias"], install=app) == 0
    assert "Nada a fazer" in capsys.readouterr().out and not (app / "data" / "atualizacoes").exists()
    assert atualizar.main(["--zip", str(same), "--forcar", "--sem-dependencias"], install=app) == 0
    assert (app / "main.py").read_text(encoding="utf-8") == "print('novo')"


def test_refuses_git_clone_bad_zip_and_running_app(tmp_path, capsys, monkeypatch):
    app = old_install(tmp_path)
    (app / ".git").mkdir()
    assert atualizar.main(["--zip", str(new_zip(tmp_path))], install=app) == 2
    assert "git pull" in capsys.readouterr().out
    shutil.rmtree(app / ".git")
    (tmp_path / "ruim.zip").write_bytes(b"nao e zip")
    assert atualizar.main(["--zip", str(tmp_path / "ruim.zip")], install=app) == 1
    assert atualizar.main(["--zip", str(new_zip(tmp_path, with_main=False))], install=app) == 1
    assert "não parece ser do SupAux" in capsys.readouterr().out
    monkeypatch.setattr(atualizar, "close_running_app", lambda wait_s=15.0: False)
    assert atualizar.main(["--zip", str(new_zip(tmp_path)), "--sem-dependencias"], install=app) == 1
    assert "continua aberto" in capsys.readouterr().out
    assert atualizar.read_version(app) == "0.50.0"  # nada foi trocado


def test_downloads_from_url(tmp_path):
    import http.server
    import threading
    from functools import partial

    web = tmp_path / "web"
    web.mkdir()
    shutil.copy(new_zip(tmp_path), web / "main.zip")
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(web))
    handler.log_message = lambda *a: None
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        app = old_install(tmp_path)
        url = f"http://127.0.0.1:{httpd.server_address[1]}/main.zip"
        assert atualizar.main(["--url", url, "--sem-dependencias"], install=app) == 0
        assert atualizar.read_version(app) == "0.60.0"
        assert atualizar.main(["--url", url + "x", "--forcar", "--sem-dependencias"], install=app) == 1
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_real_run_from_inside_the_folder_being_replaced(tmp_path):
    """Como no atualizar.bat: o script roda de dentro de scripts\\, que ele mesmo substitui."""
    app = old_install(tmp_path)
    done = subprocess.run([sys.executable, str(app / "scripts" / "atualizar.py"), "--zip",
                           str(new_zip(tmp_path)), "--sem-dependencias"],
                          cwd=app, capture_output=True, text=True, timeout=120,
                          env={**__import__("os").environ, "PYTHONUTF8": "1", "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stdout + done.stderr
    assert atualizar.read_version(app) == "0.60.0" and "Pronto: SupAux 0.60.0" in done.stdout


# ------------------- pedir ao SupAux aberto que feche (canal de instância única) ------------------- #
SERVER = textwrap.dedent(r'''
    import sys
    from PyQt6.QtCore import QCoreApplication, QTimer
    from PyQt6.QtNetwork import QLocalServer
    app = QCoreApplication(sys.argv[:1])
    QLocalServer.removeServer(sys.argv[1])
    server = QLocalServer()
    assert server.listen(sys.argv[1])
    print("PRONTO", flush=True)
    def on_conn():
        conn = server.nextPendingConnection()
        conn.waitForReadyRead(1000)
        if bytes(conn.readAll().data()).strip() == b"quit":
            print("FECHANDO", flush=True)
            QTimer.singleShot(200, app.quit)
    server.newConnection.connect(on_conn)
    QTimer.singleShot(20000, app.quit)
    app.exec()
''')


def test_close_running_app_asks_the_instance_to_quit(tmp_path, monkeypatch):
    pytest.importorskip("PyQt6.QtNetwork")
    from PyQt6.QtWidgets import QApplication

    # na suíte, a aplicação Qt tem que ser a de interface (outros testes abrem janelas);
    # o atualizar.bat roda em processo próprio e cria a dele
    QApplication.instance() or _APPS.append(QApplication([]))
    monkeypatch.undo()  # usa a função de verdade
    key = f"SupAux-teste-{tmp_path.name}"
    monkeypatch.setattr(atualizar, "SINGLE_INSTANCE_KEY", key)
    script = tmp_path / "srv.py"
    script.write_text(SERVER, encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(script), key], stdout=subprocess.PIPE, text=True,
                            env={**__import__("os").environ, "QT_QPA_PLATFORM": "offscreen"})
    try:
        assert proc.stdout.readline().strip() == "PRONTO"
        assert atualizar.close_running_app(wait_s=10) is True
        assert proc.wait(15) == 0 and "FECHANDO" in proc.stdout.read()
    finally:
        if proc.poll() is None:
            proc.kill()
    assert atualizar.close_running_app(wait_s=1) is True  # ninguém aberto: segue


def test_app_handles_the_quit_message():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    assert 'elif message == b"quit":' in source and "QTimer.singleShot(0, tray.quit)" in source


def test_bat_is_ascii_crlf_and_runs_in_one_block():
    raw = (ROOT / "atualizar.bat").read_bytes()
    assert all(b < 128 for b in raw) and raw.count(b"\n") == raw.count(b"\r\n")
    text = raw.decode("ascii")
    body = text[text.index("\r\n(\r\n"):]
    assert 'scripts\\atualizar.py %*' in body and body.rstrip().endswith(")")  # tudo dentro do bloco


def test_docs_mention_atualizar_bat():
    for doc in ("README.md", "docs/IMPLANTACAO.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "atualizar.bat" in (ROOT / doc).read_text(encoding="utf-8"), doc
