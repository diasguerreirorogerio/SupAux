"""O autoteste do .exe passa em todo tipo de build, inclusive o comercial com servidor de licenças."""
import shutil
from pathlib import Path

import pytest

import core.agent as agent_mod
import core.license_key as license_key
import main
from core import license as lic
from core.config import AppSettings

ROOT = Path(__file__).resolve().parents[1]
KEYS = lic.generate_keys()
SERVER = "https://licencas.exemplo.com"


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Cópia mínima do pacote: o autoteste usa a pasta do programa, e a licença grava estado nela."""
    root = tmp_path / "programa"
    root.mkdir()
    shutil.copy2(ROOT / "CHANGELOG.md", root / "CHANGELOG.md")
    shutil.copytree(ROOT / "docs" / "manual", root / "docs" / "manual")
    shutil.copytree(ROOT / "data", root / "data", ignore=shutil.ignore_patterns(
        "index", "conversas", "teste.json", ".licenca_visto", "licenca.json"))
    monkeypatch.chdir(root)  # o monkeypatch devolve a pasta original no fim do teste
    monkeypatch.setattr(main, "PROJECT_ROOT", root)
    for name in ("SUPAUX_SERVIDOR_LICENCAS", "SUPAUX_LICENCA", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return root


def configure(monkeypatch, public_key, server):
    monkeypatch.setattr(license_key, "PUBLIC_KEY", public_key)
    monkeypatch.setattr(license_key, "SERVER_URL", server)


MODES = [("livre", "", ""), ("comercial sem servidor", KEYS[1], ""), ("comercial com servidor", KEYS[1], SERVER)]


@pytest.mark.parametrize("label,public_key,server", MODES, ids=[m[0] for m in MODES])
def test_selftest_passes_in_every_build_mode(project, monkeypatch, label, public_key, server):
    configure(monkeypatch, public_key, server)
    result = project / "resultado.txt"
    assert main.run_selftest(result) == 0, result.read_text(encoding="utf-8")
    text = result.read_text(encoding="utf-8")
    assert "SELFTEST OK" in text
    for item in ("banco só leitura (sqlglot)", "/explicar-sql", "/licenca", "janela do chat"):
        assert f"ok   {item}" in text, item


def test_the_scenario_really_has_the_license_blocking_commands(project, monkeypatch):
    """Sem isto o teste acima seria vazio: no build comercial com servidor o `/sql` É barrado pela licença."""
    configure(monkeypatch, KEYS[1], SERVER)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    blocked = agent.invoke("/sql DELETE FROM x")
    assert "está bloqueado" in blocked and "bloqueada" not in blocked  # a licença barra antes do validador
    assert "bloqueada" in agent._cmd_sql("DELETE FROM x")  # o validador, esse sim, recusa a escrita


def test_selftest_does_not_unlock_anything(project, monkeypatch):
    configure(monkeypatch, KEYS[1], SERVER)
    assert main.run_selftest(project / "r.txt") == 0
    assert not (project / "data" / "licenca.json").exists() and not (project / "data" / "teste.json").exists()
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "está bloqueado" in agent.invoke("/sql select 1")  # depois do autoteste, o app segue sem licença


def test_selftest_still_catches_a_real_failure_in_a_commercial_build(project, monkeypatch):
    configure(monkeypatch, KEYS[1], SERVER)
    monkeypatch.setattr(agent_mod.HybridAgent, "_cmd_sql", lambda self, arg: "executei a escrita")  # validador quebrado
    result = project / "r.txt"
    assert main.run_selftest(result) == 1
    assert "FALHA banco só leitura (sqlglot)" in result.read_text(encoding="utf-8")


def test_the_workflow_still_gates_the_zip_on_the_selftest():
    import yaml

    flow = yaml.safe_load((ROOT / ".github" / "workflows" / "build-exe.yml").read_text(encoding="utf-8"))
    names = [s.get("name", "") for s in flow["jobs"]["build-exe"]["steps"]]
    assert names.index(next(n for n in names if n.startswith("Autoteste"))) < names.index("Compactar")
