"""Backup e restauração do banco de licenças."""
import os
import sqlite3
import sys
import threading
import types
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from servidor_licencas import __main__ as cli
from servidor_licencas import backup as bk
from servidor_licencas.store import Store

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 3, 9, 0, 0)


def make_db(tmp_path, licenses=3):
    path = tmp_path / "licencas.db"
    store = Store(path)
    keys = [store.create(f"Cliente {n}", "equipe", 2, date(2027, 1, 1))["chave"] for n in range(licenses)]
    return path, store, keys


def rows(path, table="licencas"):
    with closing(sqlite3.connect(str(path))) as db:
        return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def open_handles(path) -> int:
    """Quantos descritores deste processo apontam para o arquivo (só onde há /proc)."""
    count = 0
    for fd in os.listdir("/proc/self/fd"):
        try:
            count += os.readlink(f"/proc/self/fd/{fd}") == str(path)
        except OSError:
            pass
    return count


# ---------------------------------- backup ----------------------------------- #
def test_backup_is_a_valid_independent_copy(tmp_path):
    path, store, keys = make_db(tmp_path)
    target = bk.backup_database(path, tmp_path / "copias", now=NOW)
    assert target.name == "licencas-20261003-090000.db" and target.parent == tmp_path / "copias"
    assert rows(target) == 3 and bk._integrity_ok(target)
    store.create("Depois do backup", "equipe", 1, date(2027, 1, 1))
    assert rows(target) == 3 and rows(path) == 4  # a cópia não acompanha o banco vivo
    assert not list((tmp_path / "copias").glob("*.parcial"))


def test_backup_is_consistent_while_the_server_keeps_writing(tmp_path):
    path, store, _ = make_db(tmp_path, licenses=1)
    stop, errors = threading.Event(), []

    def writer():
        number = 0
        while not stop.is_set():
            try:
                store.create(f"Escrita {number}", "equipe", 1, date(2027, 1, 1))
                number += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
                return

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        copies = [bk.backup_database(path, tmp_path / "copias", keep=10, now=NOW + timedelta(seconds=i))
                  for i in range(5)]
    finally:
        stop.set()
        thread.join(timeout=10)
    assert not errors
    counts = [rows(c) for c in copies]
    assert all(bk._integrity_ok(c) for c in copies) and counts == sorted(counts) and counts[0] >= 1


def test_retention_keeps_only_the_newest_and_leaves_other_files(tmp_path):
    path, _, _ = make_db(tmp_path)
    folder = tmp_path / "copias"
    folder.mkdir()
    (folder / "anotacao.txt").write_text("não mexer", encoding="utf-8")
    for minute in range(6):
        bk.backup_database(path, folder, keep=3, now=NOW + timedelta(minutes=minute))
    names = [p.name for p in bk.list_backups(folder)]
    assert names == ["licencas-20261003-090300.db", "licencas-20261003-090400.db", "licencas-20261003-090500.db"]
    assert (folder / "anotacao.txt").read_text(encoding="utf-8") == "não mexer"


def test_two_backups_in_the_same_second_do_not_overwrite_each_other(tmp_path):
    path, _, _ = make_db(tmp_path)
    first = bk.backup_database(path, tmp_path / "c", now=NOW)
    second = bk.backup_database(path, tmp_path / "c", now=NOW)
    assert first != second and first.exists() and second.exists()


def test_backup_errors_leave_nothing_behind(tmp_path):
    with pytest.raises(bk.BackupError, match="não encontrado"):
        bk.backup_database(tmp_path / "nao_existe.db", tmp_path / "c")
    path, _, _ = make_db(tmp_path)
    with pytest.raises(bk.BackupError, match="1 ou mais"):
        bk.backup_database(path, tmp_path / "c", keep=0)
    broken = tmp_path / "quebrado.db"
    broken.write_bytes(b"isto nao e um banco sqlite " * 100)
    with pytest.raises(bk.BackupError):
        bk.backup_database(broken, tmp_path / "c2")
    leftovers = list((tmp_path / "c2").glob("*")) if (tmp_path / "c2").exists() else []
    assert leftovers == []  # nem cópia pela metade nem arquivo temporário


# --------------------------------- restauração -------------------------------- #
def test_restore_into_an_empty_place_and_full_cycle(tmp_path):
    path, store, keys = make_db(tmp_path)
    backup_file = bk.backup_database(path, tmp_path / "c", now=NOW)
    store.close()
    path.unlink()  # perdeu o servidor
    assert bk.restore_database(backup_file, path) is None
    restored = Store(path)
    assert restored.get(keys[0])["cliente"] == "Cliente 0" and len(restored.list()) == 3


def test_restore_refuses_to_overwrite_without_force_and_keeps_the_old_one(tmp_path):
    path, store, keys = make_db(tmp_path, licenses=2)
    backup_file = bk.backup_database(path, tmp_path / "c", now=NOW)
    store.create("Mais recente", "equipe", 1, date(2027, 1, 1))  # só no banco atual
    with pytest.raises(bk.BackupError, match="--forcar"):
        bk.restore_database(backup_file, path)
    assert rows(path) == 3  # nada mudou
    store.close()  # restaurar exige o servidor parado (no Windows não se troca um arquivo aberto)
    safety = bk.restore_database(backup_file, path, force=True, now=NOW)
    assert rows(path) == 2 and safety is not None and rows(safety) == 3  # o atual ficou guardado
    assert ".antes-da-restauracao-20261003-090000" in safety.name


def test_restore_rejects_files_that_are_not_a_license_backup(tmp_path):
    path, store, _ = make_db(tmp_path)
    garbage = tmp_path / "lixo.db"
    garbage.write_bytes(b"nao sou um banco " * 200)
    other = tmp_path / "outro.db"
    with closing(sqlite3.connect(str(other))) as db:
        db.execute("CREATE TABLE coisas (x)")
    for bad in (garbage, other):
        with pytest.raises(bk.BackupError, match="íntegro"):
            bk.restore_database(bad, path, force=True)
    with pytest.raises(bk.BackupError, match="não encontrado"):
        bk.restore_database(tmp_path / "nada.db", path)
    assert rows(path) == 3 and not list(tmp_path.glob("*.antes-da-restauracao*"))  # o banco ficou intocado
    store.close()


def test_restore_drops_leftover_wal_files(tmp_path):
    path, store, _ = make_db(tmp_path)
    backup_file = bk.backup_database(path, tmp_path / "c", now=NOW)
    store.close()
    for suffix in ("-wal", "-shm"):
        Path(str(path) + suffix).write_bytes(b"resto do banco antigo")
    bk.restore_database(backup_file, path, force=True)
    assert not Path(str(path) + "-wal").exists() and not Path(str(path) + "-shm").exists()


# ------------------------------------ comandos ------------------------------------ #
def test_cli_backup_and_restore(tmp_path, capsys):
    path, store, _ = make_db(tmp_path)
    store.close()  # o servidor está parado quando se restaura
    env = {"LICENCAS_BANCO": str(path)}  # sem chave privada: backup não precisa dela
    assert cli.run_backup([], env) == 0
    assert len(bk.list_backups(tmp_path / "backups")) == 1  # padrão: backups/ ao lado do banco
    assert "Backup gravado" in capsys.readouterr().out
    custom = tmp_path / "fora"
    for _ in range(4):
        assert cli.run_backup([str(custom), "--manter", "2"], env) == 0
    assert len(bk.list_backups(custom)) == 2
    assert cli.run_backup([], {"LICENCAS_BANCO": str(tmp_path / "nao_existe.db")}) == 1
    assert "ERRO" in capsys.readouterr().out
    newest = bk.list_backups(custom)[-1]
    assert cli.run_restore([str(newest)], env) == 1  # o banco existe: pede --forcar
    assert cli.run_restore([str(newest), "--forcar"], env) == 0
    assert "Reinicie o servidor" in capsys.readouterr().out
    assert cli.run_restore([str(tmp_path / "nada.db")], env) == 1


def test_main_routes_commands_and_keeps_serving_by_default(tmp_path, monkeypatch, capsys):
    path, _, _ = make_db(tmp_path)
    monkeypatch.setenv("LICENCAS_BANCO", str(path))
    assert cli.main(["backup", str(tmp_path / "x")]) == 0
    assert cli.main(["comando-desconhecido"]) == 2 and "Uso:" in capsys.readouterr().out
    calls = []
    monkeypatch.setattr(cli, "build_from_env", lambda: "APP")
    # módulo falso: o teste vale também onde o uvicorn não está instalado (job do Windows)
    monkeypatch.setitem(sys.modules, "uvicorn", types.SimpleNamespace(run=lambda app, **kw: calls.append((app, kw))))
    assert cli.main([]) == 0 and calls[0][0] == "APP" and calls[0][1]["port"] == 8080


# ------------------------------- implantação e docs ------------------------------- #
def test_compose_has_a_daily_backup_service_on_the_same_volume():
    compose = yaml.safe_load((ROOT / "servidor_licencas" / "docker-compose.yml").read_text(encoding="utf-8"))
    service = compose["services"]["backup"]
    command = " ".join(service["command"])
    assert "servidor_licencas backup /dados/backups" in command and "86400" in command
    assert any(v.startswith("dados:/dados") for v in service["volumes"])
    assert "env_file" not in service  # o backup não recebe segredos
    dockerfile = (ROOT / "servidor_licencas" / "Dockerfile").read_text(encoding="utf-8")
    assert "LICENCAS_BANCO=/dados/licencas.db" in dockerfile  # o mesmo banco que o servidor usa


def test_ci_exercises_backup_inside_the_container():
    flow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    text = "\n".join(s.get("run", "") for s in flow["jobs"]["imagem-servidor"]["steps"])
    assert text.count("python -m servidor_licencas backup /dados/backups") == 2 and "wc -l" in text


def test_docs_explain_backup_and_restore():
    readme = (ROOT / "servidor_licencas" / "README.md").read_text(encoding="utf-8")
    for needle in ("Backup e restauração", "python -m servidor_licencas backup", "restaurar", "--forcar",
                   "fora da máquina"):
        assert needle in readme, needle
    guide = (ROOT / "docs" / "COLOCAR_A_VENDA.md").read_text(encoding="utf-8")
    assert "backups" in guide and "restaurar" in guide


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="conta descritores abertos via /proc")
def test_backup_and_checks_leave_no_file_open(tmp_path):
    """Conexão esquecida segura o arquivo e, no Windows, impede apagar ou renomear (WinError 32)."""
    path, store, _ = make_db(tmp_path)
    target = bk.backup_database(path, tmp_path / "copias", now=NOW)
    assert open_handles(target) == 0 and open_handles(target.with_suffix(".parcial")) == 0
    for _ in range(3):
        assert bk._integrity_ok(target) and bk._has_licenses_table(target)
    assert open_handles(target) == 0
    store.close()
    assert open_handles(path) == 0  # fechado de verdade
