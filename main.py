"""Ponto de entrada do SupAux.

Uso:
    python main.py               # libera o terminal e roda em segundo plano (bandeja)
    python main.py --foreground  # mantém no terminal, com logs no console (debug)
    pythonw main.py              # Windows: inicia direto sem janela de console

Apenas uma instância roda por vez: iniciar de novo apenas traz o chat para frente.
"""
from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv
from PyQt6.QtCore import QLibraryInfo, QLocale, QStandardPaths, QTimer, QTranslator
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from core import team
from core.agent import build_agent
from core.config import APP_DISPLAY_NAME, APP_NAME, ORG_NAME, AppSettings
from gui import theme
from gui.tray_app import TrayApp

SINGLE_INSTANCE_KEY = "SupAux-single-instance"
DETACHED_ENV = "SUPAUX_DETACHED"
# No executável (PyInstaller), dados e .env ficam ao lado do SupAux.exe
PROJECT_ROOT = (Path(sys.executable).parent if getattr(sys, "frozen", False)
                else Path(__file__).resolve().parent)


# --------------------------------------------------------------------------- #
# Execução em segundo plano (não prender o terminal)
# --------------------------------------------------------------------------- #
def relaunch_detached() -> bool:
    """Reinicia o próprio processo desacoplado do terminal. Retorna True se conseguiu."""
    env = {**os.environ, DETACHED_ENV: "1"}
    args = [a for a in sys.argv[1:] if a != "--foreground"]
    try:
        if sys.platform == "win32":
            pythonw = Path(sys.executable).with_name("pythonw.exe")
            exe = str(pythonw if pythonw.exists() else sys.executable)
            flags = (
                subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NEW_PROCESS_GROUP
                | subprocess.CREATE_NO_WINDOW
            )
            subprocess.Popen(
                [exe, str(Path(__file__).resolve()), *args],
                env=env, cwd=PROJECT_ROOT, creationflags=flags, close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        else:
            subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), *args],
                env=env, cwd=PROJECT_ROOT, start_new_session=True, close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
    except OSError as exc:
        print(f"Não foi possível iniciar em segundo plano ({exc}); seguindo em primeiro plano.")
        return False
    return True


def should_detach(foreground: bool) -> bool:
    if foreground or os.environ.get(DETACHED_ENV) or getattr(sys, "frozen", False):
        return False
    # Só faz sentido se houver um terminal preso a este processo
    return sys.stdout is not None and sys.stdout.isatty()


# --------------------------------------------------------------------------- #
# Logging (com pythonw não há console, então o log vai para arquivo)
# --------------------------------------------------------------------------- #
def setup_logging(console: bool) -> Path:
    log_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "supaux.log"
    handlers: list[logging.Handler] = [
        RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    ]
    if console and sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )
    return log_file


# --------------------------------------------------------------------------- #
# Instância única
# --------------------------------------------------------------------------- #
def notify_running_instance() -> bool:
    """Se já existe uma instância, pede para ela mostrar o chat e retorna True."""
    socket = QLocalSocket()
    socket.connectToServer(SINGLE_INSTANCE_KEY)
    if socket.waitForConnected(300):
        socket.write(b"show")
        socket.waitForBytesWritten(300)
        socket.disconnectFromServer()
        return True
    return False


def start_instance_server(tray: TrayApp) -> QLocalServer:
    server = QLocalServer(tray)
    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)  # limpa socket órfão de um crash
    server.listen(SINGLE_INSTANCE_KEY)

    def on_new_connection() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.waitForReadyRead(300)
            message = bytes(conn.readAll().data()).strip()
            if message == b"show":
                tray.chat.show_and_raise()
            elif message == b"quit":  # atualizar.bat: fecha para trocar os arquivos
                QTimer.singleShot(0, tray.quit)
            conn.disconnectFromServer()

    server.newConnection.connect(on_new_connection)
    return server


def install_translations(app: QApplication) -> None:
    """Traduz os textos padrão do Qt (botões de diálogos, menus de contexto) para pt-BR."""
    translator = QTranslator(app)
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil), "qtbase", "_", path):
        app.installTranslator(translator)


# --------------------------------------------------------------------------- #
def _license_roundtrip() -> bool:
    """Assina e confere uma licença com chaves descartáveis (prova que a criptografia está no pacote)."""
    from datetime import date

    from core import license as licensing

    private, public = licensing.generate_keys()
    payload = licensing.issue(private, "Autoteste", "equipe", 1, date(2099, 1, 1))
    ok = licensing.verify(payload, public)["cliente"] == "Autoteste"
    payload["dados"]["vagas"] = 99  # adulterada: precisa ser recusada
    try:
        licensing.verify(payload, public)
        return False
    except licensing.LicenseError:
        return ok


def run_selftest(result_file: Path) -> int:
    """Autoteste do pacote (CI do .exe): sobe o agente e a janela sem bandeja nem IA e
    confere o essencial. Grava o resultado em `result_file`; sai com 0 se tudo certo."""
    import traceback

    from core.config import APP_VERSION

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.pop("OPENAI_API_KEY", None)  # sempre offline: sem rede nem custo
    lines: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        lines.append(f"{'ok  ' if ok else 'FALHA'} {name}" + (f" - {detail}" if detail else ""))
        if not ok:
            raise AssertionError(name)

    try:
        os.chdir(PROJECT_ROOT)
        app = QApplication.instance() or QApplication(sys.argv[:1])
        agent = build_agent(AppSettings(save_history=False))
        check("agente offline", not agent.llm_available)
        check("/status", "IA" in agent.invoke("/status"))
        check("/novidades (CHANGELOG no pacote)", APP_VERSION in agent.invoke("/novidades"))
        check("/manual (docs ao lado do programa)", "Abrir o manual" in agent.invoke("/manual"))
        check("busca na base", "Comando desconhecido" not in agent.invoke("/buscar certificado"))
        # Estas duas conferências chamam o tratador do comando, sem a camada de licença: o autoteste
        # mede o PACOTE (sqlglot, psycopg…), e num build comercial sem licença o `/sql` seria barrado
        # antes de chegar ao validador. O `--selftest` só roda os testes e sai: não libera nada.
        check("banco só leitura (sqlglot)", "bloqueada" in agent._cmd_sql("DELETE FROM x"))
        check("/explicar-sql", "O que a consulta faz" in agent._explain_sql(
            "SELECT id FROM t WHERE a = 1"))
        check("/licenca", "Licença" in agent.invoke("/licenca"))
        check("assinatura de licença (cryptography)", _license_roundtrip())
        from gui.chat_window import ChatWindow

        window = ChatWindow(agent)
        check("janela do chat", window.isVisible() is False)  # criada, sem aparecer
        from gui.screen_recorder import availability

        check("gravação da tela (multimídia do Qt)", *availability())
        window.shutdown()
        window.deleteLater()
        app.processEvents()
        lines.append(f"SELFTEST OK versao {APP_VERSION}")
        code = 0
    except Exception:  # noqa: BLE001 - qualquer falha reprova o pacote
        lines.append(traceback.format_exc())
        code = 1
    Path(result_file).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_DISPLAY_NAME)
    parser.add_argument("--foreground", action="store_true",
                        help="não desacopla do terminal (útil para debug)")
    parser.add_argument("--show", action="store_true", help="abre o chat ao iniciar")
    parser.add_argument("--selftest", metavar="ARQUIVO",
                        help="testa o pacote por dentro, grava o resultado no arquivo e sai")
    opts = parser.parse_args()

    if opts.selftest:
        return run_selftest(Path(opts.selftest))

    if should_detach(opts.foreground) and relaunch_detached():
        print("SupAux iniciado em segundo plano. Procure o ícone na bandeja do sistema.")
        return 0

    os.chdir(PROJECT_ROOT)  # caminhos relativos (ex.: data/knowledge_base) estáveis
    load_dotenv(PROJECT_ROOT / ".env")  # OPENAI_API_KEY e demais segredos

    app = QApplication(sys.argv)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setQuitOnLastWindowClosed(False)  # fechar a janela NÃO encerra o app
    app.setWindowIcon(theme.create_app_icon())
    app.setFont(theme.app_font())
    prefs = AppSettings.load()
    prefs, team_notice = team.bootstrap(prefs)  # pasta da equipe (.env) e config. padrão
    if team_notice:
        prefs.save()  # antes de montar o agente, que lê as configurações de novo
    theme.apply_theme(app, prefs.theme, prefs.font_size)
    install_translations(app)

    log_file = setup_logging(console=opts.foreground)
    log = logging.getLogger("supaux")

    if notify_running_instance():
        log.info("Já existe uma instância em execução; chat trazido para frente.")
        return 0

    log.info("Iniciando SupAux (log: %s)", log_file)
    tray = TrayApp(app, build_agent(), env_path=PROJECT_ROOT / ".env")  # sem chave: modo offline
    tray.instance_server = start_instance_server(tray)  # referência mantém o servidor vivo
    tray.start()
    if team_notice:
        tray.chat.add_message(team_notice, "bot")
    if opts.show:
        tray.chat.show_and_raise()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
