"""O CI constrói e testa a imagem Docker do servidor de licenças."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))


def test_ci_can_be_started_by_hand_and_keeps_other_jobs():
    flow = workflow()
    triggers = flow.get("on", flow.get(True))
    assert "workflow_dispatch" in triggers and "pull_request" in triggers
    assert {"test-linux", "test-windows", "imagem-servidor"} <= set(flow["jobs"])


def test_image_job_builds_runs_and_checks_the_container():
    job = workflow()["jobs"]["imagem-servidor"]
    assert job["runs-on"] == "ubuntu-latest"
    text = "\n".join(step.get("run", "") for step in job["steps"])
    assert "docker build -f servidor_licencas/Dockerfile" in text
    assert "docker compose config" in text
    for check in ("/saude", "/planos/", "/manual/", "/admin/licencas", "/v1/licenca", "docker restart",
                  "id -u", "Health.Status"):
        assert check in text, check
    assert "10001" in text  # o usuário sem privilégios do Dockerfile
    assert any(step.get("if") == "failure()" for step in job["steps"])  # logs quando falha


def test_job_uses_the_same_user_and_port_as_the_dockerfile():
    dockerfile = (ROOT / "servidor_licencas" / "Dockerfile").read_text(encoding="utf-8")
    assert "--uid 10001" in dockerfile and "8080" in dockerfile
    assert "licenca" in "\n".join(s.get("run", "") for s in workflow()["jobs"]["imagem-servidor"]["steps"])


def test_job_never_pipes_curl_into_grep_q():
    """`curl | grep -q` com pipefail falha de vez em quando (curl: (23)); a resposta é guardada antes."""
    text = "\n".join(step.get("run", "") for step in workflow()["jobs"]["imagem-servidor"]["steps"])
    assert "pipefail" in text
    assert not re.search(r"\|\s*grep\s+-q", text), "use grep -q <<<\"$resposta\" em vez de um pipe"
