"""Ativação e renovação da licença pelo servidor de licenças (fornecedor).

`/licenca ativar SUPX-XXXX-XXXX-XXXX` pede a licença assinada ao servidor, confere a assinatura
e a grava em `data/licenca.json`. Depois disso o SupAux renova sozinho ao abrir, quando faltam
45 dias ou menos para vencer (no máximo uma tentativa por dia). Sem internet, nada muda: vale a
licença que já está no computador. O endereço do servidor vem de `SUPAUX_SERVIDOR_LICENCAS`
(.env) ou do build comercial (`core/license_key.py`).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import uuid
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

from core import license as licensing

log = logging.getLogger(__name__)

ENV_SERVER = "SUPAUX_SERVIDOR_LICENCAS"
RENEW_WITHIN_DAYS = 45
CHECK_FILE = "licenca_renovacao.txt"
KEY_PATTERN = re.compile(r"^SUPX-[A-Z0-9]{4}(-[A-Z0-9]{4}){2}$", re.IGNORECASE)


def looks_like_key(text: str) -> bool:
    return bool(KEY_PATTERN.match(text.strip()))


def server_url(env=None) -> str:
    env = os.environ if env is None else env
    if env.get(ENV_SERVER, "").strip():
        return env[ENV_SERVER].strip().rstrip("/")
    from core.license_key import SERVER_URL

    return SERVER_URL.rstrip("/")


def _identity() -> tuple[str, str]:
    from core import team  # import tardio: team puxa a configuração (Qt)

    return team.user_name(), team.machine_name()


def _post_json(url: str, path: str, payload: dict, timeout: float) -> dict:
    """POST JSON ao servidor de licenças; erros viram LicenseError com a mensagem do servidor."""
    request = urllib.request.Request(f"{url}{path}", data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("detail", "")
        except (ValueError, OSError):
            detail = ""
        raise licensing.LicenseError(str(detail) or f"o servidor recusou (HTTP {exc.code})") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise licensing.LicenseError(f"não consegui falar com o servidor de licenças ({url})") from exc


def request_license(key: str, public_key: str, url: str, analyst: str, machine: str,
                    version: str = "", timeout: float = 8.0) -> dict:
    """Pede ao servidor a licença assinada. Levanta LicenseError com a mensagem do servidor."""
    payload = _post_json(url, "/v1/licenca", {"chave": key.strip().upper(), "analista": analyst,
                                              "computador": machine, "versao": version}, timeout)
    licensing.verify(payload, public_key)  # nunca confia no que veio: confere a assinatura
    return payload


def _save(payload: dict, data_dir: Path) -> None:
    target = Path(data_dir) / licensing.LICENSE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def activate_online(key: str, public_key: str | None = None, url: str | None = None,
                    data_dir: Path = Path("data"), now: datetime | None = None,
                    identity: tuple[str, str] | None = None) -> licensing.Status:
    if public_key is None:
        from core.license_key import PUBLIC_KEY as public_key
    if not public_key:
        raise licensing.LicenseError("esta é a versão livre do SupAux: não precisa de licença")
    url = url if url is not None else server_url()
    if not url:
        raise licensing.LicenseError("o endereço do servidor de licenças não está configurado "
                                     f"(defina {ENV_SERVER} no .env) — ou ative com o arquivo "
                                     "`/licenca ativar <arquivo>`")
    analyst, machine = identity or _identity()
    from core.config import APP_VERSION

    payload = request_license(key, public_key, url, analyst, machine, APP_VERSION)
    _save(payload, data_dir)
    return licensing.evaluate(public_key, None, data_dir, now, env={})


def renew_if_due(public_key: str | None = None, url: str | None = None,
                 data_dir: Path = Path("data"), now: datetime | None = None,
                 identity: tuple[str, str] | None = None) -> str:
    """Renova a licença local junto ao servidor, se for hora. Devolve um aviso ('' = nada a dizer)."""
    if public_key is None:
        from core.license_key import PUBLIC_KEY as public_key
    url = url if url is not None else server_url()
    path = Path(data_dir) / licensing.LICENSE_FILE
    if not public_key or not url or not path.is_file():
        return ""
    today = (now or datetime.now()).date()
    try:
        data = licensing.verify(json.loads(path.read_text(encoding="utf-8-sig")), public_key)
        key, expires = str(data["chave"]), date.fromisoformat(str(data["validade"]))
    except (OSError, ValueError, KeyError, TypeError, licensing.LicenseError):
        return ""  # licença de arquivo (sem chave) ou ilegível: nada a renovar por aqui
    if (expires - today).days > RENEW_WITHIN_DAYS:
        return ""
    marker = Path(data_dir) / CHECK_FILE
    try:
        if marker.read_text(encoding="utf-8").strip() == today.isoformat():
            return ""  # já tentou hoje
    except OSError:
        pass
    try:
        marker.write_text(today.isoformat(), encoding="utf-8")
    except OSError:
        pass
    try:
        analyst, machine = identity or _identity()
        from core.config import APP_VERSION

        payload = request_license(key, public_key, url, analyst, machine, APP_VERSION)
        new_expires = date.fromisoformat(str(licensing.verify(payload, public_key)["validade"]))
    except (licensing.LicenseError, KeyError, ValueError) as exc:
        log.info("Renovação da licença não feita: %s", exc)
        return ""
    if new_expires > expires:
        _save(payload, data_dir)
        return f"🔑 Licença renovada automaticamente até {new_expires:%d/%m/%Y}."
    return ""


def _local_key(public_key: str, data_dir: Path) -> str:
    """Chave da licença gravada neste computador (só licenças ativadas por chave têm uma)."""
    path = Path(data_dir) / licensing.LICENSE_FILE
    try:
        data = licensing.verify(json.loads(path.read_text(encoding="utf-8-sig")), public_key)
        return str(data["chave"])
    except (OSError, ValueError, KeyError, TypeError, licensing.LicenseError) as exc:
        raise licensing.LicenseError("não há licença ativada por chave neste computador; use "
                                     "`/licenca ativar SUPX-XXXX-XXXX-XXXX` primeiro") from exc


def _require(public_key: str | None, url: str | None) -> tuple[str, str]:
    if public_key is None:
        from core.license_key import PUBLIC_KEY as public_key
    if not public_key:
        raise licensing.LicenseError("esta é a versão livre do SupAux: não precisa de licença")
    url = url if url is not None else server_url()
    if not url:
        raise licensing.LicenseError("o endereço do servidor de licenças não está configurado "
                                     f"(defina {ENV_SERVER} no .env)")
    return public_key, url


def refresh_now(public_key: str | None = None, url: str | None = None,
                data_dir: Path = Path("data"), now: datetime | None = None,
                identity: tuple[str, str] | None = None) -> licensing.Status:
    """`/licenca atualizar`: pede a licença de novo ao servidor agora (depois de pagar)."""
    public_key, url = _require(public_key, url)
    key = _local_key(public_key, data_dir)
    analyst, machine = identity or _identity()
    from core.config import APP_VERSION

    _save(request_license(key, public_key, url, analyst, machine, APP_VERSION), data_dir)
    return licensing.evaluate(public_key, None, data_dir, now, env={})


def renewal_link(period: str, public_key: str | None = None, url: str | None = None,
                 data_dir: Path = Path("data"), timeout: float = 20.0) -> dict:
    """`/licenca renovar`: pede ao servidor um pedido de renovação e devolve {'link', 'valor'}."""
    public_key, url = _require(public_key, url)
    key = _local_key(public_key, data_dir)
    return _post_json(url, "/v1/pedidos/renovar", {"chave": key, "periodo": period}, timeout)


def _raw_machine_guid() -> str:
    """Identificador do sistema operacional (Windows: MachineGuid; Linux: machine-id)."""
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                return str(winreg.QueryValueEx(key, "MachineGuid")[0])
        for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            try:
                return Path(path).read_text(encoding="utf-8").strip()
            except OSError:
                continue
    except OSError:
        pass
    return ""


def machine_id() -> str:
    """Identificador estável deste computador (hash: o servidor não vê o identificador de verdade)."""
    raw = _raw_machine_guid() or f"{uuid.getnode():012x}"
    return hashlib.sha256(("supaux:" + raw).encode()).hexdigest()


def start_trial(public_key: str | None = None, url: str | None = None,
                data_dir: Path = Path("data"), now: datetime | None = None,
                identity: tuple[str, str] | None = None, email: str = "",
                machine: str | None = None) -> licensing.Status:
    """`/licenca teste`: pede ao servidor o teste grátis (uma vez por computador)."""
    public_key, url = _require(public_key, url)
    analyst, computer = identity or _identity()
    from core.config import APP_VERSION

    payload = _post_json(url, "/v1/teste", {"maquina": machine or machine_id(), "analista": analyst,
                                            "computador": computer, "email": email.strip(),
                                            "versao": APP_VERSION}, 15.0)
    licensing.verify(payload, public_key)
    _save(payload, data_dir)
    return licensing.evaluate(public_key, None, data_dir, now, env={})
