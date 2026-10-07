"""Revisão do servidor: endereço real atrás do proxy, vaga reservada sem corrida e memória limitada."""
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
import httpx  # noqa: E402
import uvicorn  # noqa: E402

from core import license as lic  # noqa: E402
from servidor_licencas import __main__ as cli  # noqa: E402
from servidor_licencas.app import MAX_TRIALS_PER_ADDRESS_PER_DAY, create_app  # noqa: E402
from servidor_licencas.portal import MAX_FAILURES, MAX_TRACKED, Limiter, prune_recent  # noqa: E402
from servidor_licencas.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 7, 10, 0)


def serve_behind_proxy(tmp_path, trusted):
    """Servidor de verdade com a mesma configuração de proxy do `python -m servidor_licencas`."""
    keys = lic.generate_keys()
    store = Store(tmp_path / "l.db")
    app = create_app(store, keys[0], "adm", lambda: NOW)
    options = cli.server_options({"LICENCAS_PROXY_CONFIAVEL": trusted})
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error",
                            proxy_headers=options["proxy_headers"], forwarded_allow_ips=options["forwarded_allow_ips"])
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.02)
    url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    return server, thread, url, store


@pytest.fixture
def stop():
    running = []
    yield running.append
    for server, thread in running:
        server.should_exit = True
        thread.join(timeout=10)


def trial(url, number, ip):
    return httpx.post(url + "/v1/teste", headers={"X-Forwarded-For": ip}, timeout=10,
                      json={"maquina": f"{number:064d}", "analista": "a", "computador": "pc"}).status_code


# ------------------------------- proxy e endereço real ------------------------------ #
def test_server_options_default_trusts_only_localhost_and_the_env_can_trust_the_proxy():
    assert cli.server_options({}) == {"host": "127.0.0.1", "port": 8080, "proxy_headers": True,
                                      "forwarded_allow_ips": "127.0.0.1"}
    options = cli.server_options({"LICENCAS_PROXY_CONFIAVEL": "*", "LICENCAS_HOST": "0.0.0.0", "LICENCAS_PORTA": "9000"})
    assert options["forwarded_allow_ips"] == "*" and options["host"] == "0.0.0.0" and options["port"] == 9000


def test_untrusted_proxy_turns_the_per_address_limit_into_a_global_one(tmp_path, stop):
    """O defeito: com o Caddy não confiável, doze pessoas diferentes dividem o mesmo 'endereço'."""
    server, thread, url, _ = serve_behind_proxy(tmp_path, "10.9.9.9")
    stop((server, thread))
    codes = [trial(url, n, f"203.0.113.{n}") for n in range(MAX_TRIALS_PER_ADDRESS_PER_DAY + 2)]
    assert codes[-2:] == [429, 429]  # pessoas inocentes barradas por causa das outras


def test_trusted_proxy_gives_each_real_client_its_own_limit(tmp_path, stop):
    server, thread, url, _ = serve_behind_proxy(tmp_path, "*")
    stop((server, thread))
    assert all(trial(url, n, f"203.0.113.{n}") == 200 for n in range(MAX_TRIALS_PER_ADDRESS_PER_DAY + 5))
    for n in range(100, 100 + MAX_TRIALS_PER_ADDRESS_PER_DAY):  # um mesmo cliente abusando...
        assert trial(url, n, "198.51.100.7") == 200
    assert trial(url, 999, "198.51.100.7") == 429  # ...é barrado
    assert trial(url, 1000, "198.51.100.8") == 200  # sem prejudicar os outros


def test_login_lockout_hits_only_the_attacking_address(tmp_path, stop):
    server, thread, url, store = serve_behind_proxy(tmp_path, "*")
    stop((server, thread))
    key = store.create("Acme", "equipe", 1, date(2027, 1, 1), email="a@acme.com", now=NOW)["chave"]

    def login(ip, email):
        return httpx.post(url + "/portal/entrar", headers={"X-Forwarded-For": ip}, timeout=10,
                          json={"chave": key, "email": email}).status_code

    for _ in range(MAX_FAILURES):
        assert login("203.0.113.9", "errado@x.com") == 401
    assert login("203.0.113.9", "a@acme.com") == 429  # o atacante fica bloqueado...
    assert login("198.51.100.1", "a@acme.com") == 200  # ...e o dono da conta, de outro endereço, entra


def test_compose_trusts_the_proxy_only_because_the_port_is_not_published():
    compose = yaml.safe_load((ROOT / "servidor_licencas" / "docker-compose.yml").read_text(encoding="utf-8"))
    service = compose["services"]["servidor"]
    assert service["environment"]["LICENCAS_PROXY_CONFIAVEL"] == "*"
    assert "ports" not in service and service["expose"] == ["8080"]  # sem isso, "*" deixaria falsificar o endereço
    readme = (ROOT / "servidor_licencas" / "README.md").read_text(encoding="utf-8")
    assert "LICENCAS_PROXY_CONFIAVEL" in readme and "X-Forwarded-For" in readme


# ------------------------------------ vaga sem corrida ------------------------------------ #
def test_claim_seat_never_exceeds_the_seats_under_concurrency(tmp_path):
    store = Store(tmp_path / "l.db")
    key = store.create("Acme", "equipe", 2, date(2027, 1, 1), now=NOW)["chave"]
    results, barrier = [], threading.Barrier(24)

    def worker(number):
        barrier.wait()
        results.append(store.claim_seat(key, f"pessoa{number}", "pc", "1", NOW, 2)[0])

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(24)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert results.count(True) == 2 and results.count(False) == 22
    assert len(store.active_analysts(key, NOW)) == 2


def test_claim_seat_semantics(tmp_path):
    store = Store(tmp_path / "l.db")
    key = store.create("Acme", "equipe", 1, date(2027, 1, 1), now=NOW)["chave"]
    assert store.claim_seat(key.lower(), "ana", "pc1", "1", NOW, 1) == (True, {"ana"})
    assert store.claim_seat(key, "ana", "pc2", "1", NOW, 1)[0] is True  # a mesma pessoa em outro PC
    granted, in_use = store.claim_seat(key, "joao", "pc3", "1", NOW, 1)
    assert granted is False and in_use == {"ana"}
    assert store.claim_seat(key, "joao", "pc3", "1", NOW + timedelta(days=31), 1)[0] is True  # a janela venceu
    assert len(store.activations(key)) == 3  # a recusa não gravou nada


def test_endpoint_still_answers_409_with_the_names_in_use(tmp_path, stop):
    server, thread, url, store = serve_behind_proxy(tmp_path, "*")
    stop((server, thread))
    key = store.create("Acme", "equipe", 1, date(2027, 1, 1), now=NOW)["chave"]
    ask = lambda who: httpx.post(url + "/v1/licenca", timeout=10, json={"chave": key, "analista": who, "computador": "pc"})
    assert ask("ana").status_code == 200
    refused = ask("joao")
    assert refused.status_code == 409 and "ana" in refused.json()["detail"]


# ----------------------------------- memória limitada ----------------------------------- #
def test_prune_recent_drops_only_expired_addresses_and_only_when_large():
    window = timedelta(hours=1)
    small = {"a": [NOW - timedelta(days=9)]}
    prune_recent(small, NOW, window)
    assert "a" in small  # tabela pequena: nem mexe
    table = {f"velho{n}": [NOW - timedelta(days=2)] for n in range(MAX_TRACKED + 5)}
    table["recente"] = [NOW - timedelta(minutes=5)]
    prune_recent(table, NOW, window)
    assert list(table) == ["recente"]


def test_limiter_does_not_grow_forever_with_random_attackers():
    limiter = Limiter()
    for n in range(MAX_TRACKED + 200):
        limiter.fail(f"chave{n}|1.2.3.4", NOW)
    later = NOW + timedelta(hours=1)
    limiter.fail("nova|5.6.7.8", later)
    assert len(limiter._failures) < 5  # o que venceu foi descartado
    assert limiter.blocked("nova|5.6.7.8", later) is False
    for _ in range(MAX_FAILURES):
        limiter.fail("alvo|9.9.9.9", later)
    assert limiter.blocked("alvo|9.9.9.9", later) is True  # a limpeza não afrouxa o bloqueio de quem está ativo
