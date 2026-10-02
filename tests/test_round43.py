"""Executável pelo GitHub: autoteste do programa, rotina do Actions e script de build."""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def workflow() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "build-exe.yml")
                          .read_text(encoding="utf-8"))


def step(job: dict, needle: str) -> dict:
    return next(s for s in job["steps"] if needle in (s.get("name", "") + s.get("uses", "")))


# -------------------------------- autoteste ---------------------------------- #
def test_selftest_passes_offline(tmp_path, monkeypatch):
    import main
    from core.config import APP_VERSION

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-nao-deve-ser-usada")  # o autoteste ignora a chave
    result = tmp_path / "resultado.txt"
    assert main.run_selftest(result) == 0
    text = result.read_text(encoding="utf-8")
    assert f"SELFTEST OK versao {APP_VERSION}" in text
    for item in ("agente offline", "banco só leitura (sqlglot)", "janela do chat",
                 "/manual (docs ao lado do programa)"):
        assert f"ok   {item}" in text, item


def test_selftest_reports_failure(tmp_path, monkeypatch):
    import main

    monkeypatch.chdir(tmp_path)

    def broken(*args, **kwargs):
        raise RuntimeError("módulo ausente no pacote")

    monkeypatch.setattr(main, "build_agent", broken)
    result = tmp_path / "resultado.txt"
    assert main.run_selftest(result) == 1
    assert "módulo ausente no pacote" in result.read_text(encoding="utf-8")


def test_selftest_flag_is_wired(monkeypatch, tmp_path):
    import main

    called = []
    monkeypatch.setattr(main, "run_selftest", lambda path: called.append(path) or 0)
    monkeypatch.setattr(sys, "argv", ["main.py", "--selftest", str(tmp_path / "r.txt")])
    assert main.main() == 0 and called == [tmp_path / "r.txt"]


# ------------------------------- rotina do GitHub ---------------------------- #
def test_workflow_triggers_and_job():
    wf = workflow()
    triggers = wf[True]  # no YAML, `on` vira True
    assert "workflow_dispatch" in triggers and triggers["push"]["tags"] == ["v*"]
    assert wf["permissions"] == {"contents": "write"}
    job = wf["jobs"]["build-exe"]
    assert job["runs-on"] == "windows-latest" and job["env"]["QT_QPA_PLATFORM"] == "offscreen"


def test_workflow_builds_tests_and_publishes():
    job = workflow()["jobs"]["build-exe"]
    assert "python scripts/build_exe.py" in step(job, "Gerar o executável")["run"]
    selftest = step(job, "Autoteste")["run"]
    assert "--selftest" in selftest and "SELFTEST OK" in selftest and "WaitForExit" in selftest
    assert "Compress-Archive" in step(job, "Compactar")["run"]
    release = step(job, "Anexar à Release")
    assert release["if"] == "github.ref_type == 'tag'"
    assert release["uses"].startswith("softprops/action-gh-release@")
    order = [s.get("name", s.get("uses", "")) for s in job["steps"]]
    assert order.index("Gerar o executável") < next(
        i for i, n in enumerate(order) if n.startswith("Autoteste")) < order.index("Compactar")


def test_workflow_rejects_tag_that_differs_from_version():
    run = step(workflow()["jobs"]["build-exe"], "Versão do SupAux")["run"]
    assert "GITHUB_REF_NAME" in run and "APP_VERSION" in run and "throw" in run


# ------------------------------- script de build ----------------------------- #
def test_build_script_collects_dynamic_modules():
    source = (ROOT / "scripts" / "build_exe.py").read_text(encoding="utf-8")
    for package in ("sqlglot", "psycopg"):
        assert f'"{package}"' in source  # carregados por nome: o PyInstaller não enxerga
    assert "--collect-submodules" in source and "docs" in source


def test_docs_explain_the_github_build():
    guide = (ROOT / "docs" / "IMPLANTACAO.md").read_text(encoding="utf-8")
    assert "Gerar executável (Windows)" in guide and "--selftest" in guide
    assert "build-exe.yml" in (ROOT / "README.md").read_text(encoding="utf-8")
