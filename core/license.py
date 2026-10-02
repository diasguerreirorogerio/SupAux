"""Licença do SupAux: arquivo assinado, verificado offline.

O fornecedor assina a licença (cliente, plano, vagas, validade) com a chave privada
Ed25519; o programa só leva a chave pública (`core/license_key.py`) e confere a
assinatura sem internet. Sem chave pública embutida, o SupAux roda livre.

Onde a licença é procurada (primeira que existir):
    SUPAUX_LICENCA (.env)  >  data/licenca.json  >  <pasta da equipe>/licenca.json
Assim a TI pode pôr UM arquivo na pasta da equipe e todos os analistas ficam cobertos.

Também se ativa/renova online pelo servidor de licenças (`core/license_client.py`).

Com servidor de licenças o teste grátis é emitido por ele (`/licenca teste`), assinado e uma vez por computador.

Situações: livre, ativa, vencendo (≤ 15 dias), tolerância (venceu há ≤ 15 dias),
expirada, inválida, teste (14 dias sem licença) e teste_expirado. Expirada, inválida e
teste_expirado bloqueiam as funções pagas; manual, busca, notas locais e `/licenca`
continuam funcionando, para o cliente nunca perder o acesso aos próprios dados.

Vagas: cada analista que abre o SupAux grava `licencas/<analista>.json` na pasta da
equipe; quem apareceu nos últimos 30 dias conta como vaga em uso. Passar do limite só
avisa (o nome do analista não é autenticado; a contagem rígida é do servidor de licenças).
"""
from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

LICENSE_FILE = "licenca.json"
ENV_LICENSE = "SUPAUX_LICENCA"
TRIAL_DAYS = 14
GRACE_DAYS = 15
WARN_DAYS = 15
TRIAL_WARN_DAYS = 3
SEAT_WINDOW_DAYS = 30
SEATS_DIR = "licencas"
TRIAL_FILE = "teste.json"
SEEN_FILE = ".licenca_visto"

PLANS = {"teste": "Teste", "equipe": "Equipe", "empresa": "Empresa"}

# Comandos que seguem liberados sem licença válida (dados do próprio analista e ajuda).
FREE_COMMANDS = frozenset({
    "/ajuda", "/help", "/?", "/licenca", "/manual", "/novidades", "/status", "/diagnostico",
    "/buscar", "/procurar", "/fontes", "/reindexar", "/glossario", "/sinonimo",
    "/roteiros", "/roteiro", "/modelos", "/modelo", "/nota", "/cliente",
    "/lembrar", "/lembretes", "/historico", "/hoje", "/salvar-conversa", "/continuar",
    "/atalhos", "/atalho", "/equipe",
})


class LicenseError(ValueError):
    """Licença ilegível, adulterada ou assinada por outra chave."""


@dataclass(frozen=True)
class Status:
    state: str  # livre, ativa, vencendo, tolerancia, expirada, invalida, teste, teste_expirado
    allowed: bool
    message: str
    customer: str = ""
    plan: str = ""
    seats: int = 0
    seats_used: int = 0
    expires: date | None = None
    days_left: int | None = None  # negativo = venceu há N dias


# ------------------------------ assinatura ----------------------------------- #
def _canonical(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def generate_keys() -> tuple[str, str]:
    """(chave privada, chave pública) em base64. A privada fica só com o fornecedor."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    raw_private = private.private_bytes(serialization.Encoding.Raw,
                                        serialization.PrivateFormat.Raw,
                                        serialization.NoEncryption())
    raw_public = private.public_key().public_bytes(serialization.Encoding.Raw,
                                                   serialization.PublicFormat.Raw)
    return base64.b64encode(raw_private).decode(), base64.b64encode(raw_public).decode()


def public_from_private(private_key: str) -> str:
    """Chave pública (base64) que corresponde a uma chave privada; ValueError se a privada for inválida."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    try:
        key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_key.strip(), validate=True))
    except (ValueError, TypeError) as exc:
        raise ValueError("chave privada inválida (esperado o texto gerado por `emitir_licenca.py chaves`)") from exc
    return base64.b64encode(key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


def sign(data: dict, private_key: str) -> dict:
    """Licença pronta para gravar: {"dados": {...}, "assinatura": "<base64>"}."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_key))
    return {"dados": data, "assinatura": base64.b64encode(key.sign(_canonical(data))).decode()}


def verify(payload: object, public_key: str) -> dict:
    """Confere a assinatura e devolve os dados. Levanta LicenseError se algo não bater."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not isinstance(payload, dict) or not isinstance(payload.get("dados"), dict) \
            or not isinstance(payload.get("assinatura"), str):
        raise LicenseError("o arquivo não é uma licença do SupAux")
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key))
        key.verify(base64.b64decode(payload["assinatura"]), _canonical(payload["dados"]))
    except (InvalidSignature, ValueError) as exc:
        raise LicenseError("assinatura inválida: a licença foi alterada ou não é deste produto") \
            from exc
    return payload["dados"]


def issue(private_key: str, customer: str, plan: str, seats: int, expires: date,
          today: date | None = None, license_id: str = "", extra: dict | None = None) -> dict:
    """Monta e assina uma licença (usado por `scripts/emitir_licenca.py`)."""
    if plan not in PLANS:
        raise ValueError(f"plano desconhecido: {plan} (use {', '.join(PLANS)})")
    if seats < 1:
        raise ValueError("a licença precisa de pelo menos 1 vaga")
    return sign({
        "id": license_id or datetime.now().strftime("%Y%m%d%H%M%S"),
        "cliente": customer, "plano": plan, "vagas": seats,
        "emitida": (today or date.today()).isoformat(), "validade": expires.isoformat(),
        **(extra or {}),
    }, private_key)


# ------------------------------ localização ---------------------------------- #
def find_license_file(team_dir: Path | None = None, data_dir: Path = Path("data"),
                      env=None) -> Path | None:
    env = os.environ if env is None else env
    candidates = []
    if env.get(ENV_LICENSE, "").strip():
        candidates.append(Path(env[ENV_LICENSE].strip().strip('"')))
    candidates.append(Path(data_dir) / LICENSE_FILE)
    if team_dir:
        candidates.append(Path(team_dir) / LICENSE_FILE)
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def _today(now: datetime | None, data_dir: Path) -> date:
    """Hoje, sem aceitar relógio voltado: vale o maior dia já visto por este programa."""
    today = (now or datetime.now()).date()
    seen_path = Path(data_dir) / SEEN_FILE
    try:
        seen = date.fromisoformat(seen_path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        seen = None
    if seen and seen > today:
        return seen
    if seen is None or seen < today:
        try:
            seen_path.parent.mkdir(parents=True, exist_ok=True)
            seen_path.write_text(today.isoformat(), encoding="utf-8")
        except OSError:
            pass
    return today


def _trial_start(data_dir: Path, today: date) -> date:
    path = Path(data_dir) / TRIAL_FILE
    try:
        return date.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["inicio"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"inicio": today.isoformat()}), encoding="utf-8")
    except OSError:
        pass
    return today


# ------------------------------ vagas em uso --------------------------------- #
def register_seat(team_dir: Path | None, analyst: str, machine: str,
                  now: datetime | None = None) -> None:
    """Marca que este analista usou o SupAux agora (só grava o próprio arquivo)."""
    if not team_dir:
        return
    now = now or datetime.now()
    path = Path(team_dir) / SEATS_DIR / f"{analyst}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"analista": analyst, "computador": machine,
                                    "visto": now.isoformat(timespec="seconds")}),
                        encoding="utf-8")
    except OSError:
        pass


def seats_used(team_dir: Path | None, now: datetime | None = None) -> int:
    if not team_dir:
        return 0
    limit = (now or datetime.now()) - timedelta(days=SEAT_WINDOW_DAYS)
    used = 0
    try:
        for path in (Path(team_dir) / SEATS_DIR).glob("*.json"):
            try:
                seen = datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["visto"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if seen >= limit:
                used += 1
    except OSError:
        pass
    return used


# ------------------------------ avaliação ------------------------------------ #
def evaluate(public_key: str | None = None, team_dir: Path | None = None,
             data_dir: Path = Path("data"), now: datetime | None = None, env=None,
             server_trial: bool = False) -> Status:
    """Situação da licença neste computador.

    `server_trial=True` (há servidor de licenças): o teste grátis vem assinado do servidor
    (`/licenca teste`) e o teste local, que qualquer um reinicia apagando um arquivo, não existe."""
    if public_key is None:
        from core.license_key import PUBLIC_KEY as public_key
    if not public_key:
        return Status("livre", True, "Versão livre: nenhuma licença é exigida.")
    today = _today(now, Path(data_dir))
    path = find_license_file(team_dir, Path(data_dir), env)
    if path is None:
        if server_trial:
            return Status("sem_licenca", False, "Nenhuma licença neste computador. Peça o teste grátis "
                          f"de {TRIAL_DAYS} dias com `/licenca teste` (precisa de internet uma vez) ou "
                          "ative a sua chave com `/licenca ativar SUPX-XXXX-XXXX-XXXX`.")
        left = TRIAL_DAYS - (today - _trial_start(Path(data_dir), today)).days
        if left > 0:
            return Status("teste", True, f"Período de teste: {left} dia(s) restante(s). "
                          "Para continuar, ative uma licença com `/licenca ativar <arquivo>`.",
                          plan="teste", days_left=left)
        return Status("teste_expirado", False, "O período de teste terminou. Ative uma licença "
                      "com `/licenca ativar <arquivo>` (ou peça a renovação ao fornecedor).",
                      plan="teste", days_left=0)
    try:
        data = verify(json.loads(path.read_text(encoding="utf-8-sig")), public_key)
        expires = date.fromisoformat(str(data["validade"]))
        seats = int(data["vagas"])
        customer, plan = str(data["cliente"]), str(data["plano"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return Status("invalida", False, f"Licença inválida ({exc}). Peça uma nova ao fornecedor.")
    left = (expires - today).days
    used = seats_used(team_dir, now)
    common = dict(customer=customer, plan=plan, seats=seats, seats_used=used,
                  expires=expires, days_left=left)
    over = (f" ⚠ {used} analista(s) usaram o SupAux nos últimos {SEAT_WINDOW_DAYS} dias, "
            f"mas a licença cobre {seats}." if used > seats else "")
    if plan == "teste":  # teste grátis do servidor: sem tolerância e com aviso curto
        if left < 0:
            return Status("teste_expirado", False, f"O teste grátis terminou em {expires:%d/%m/%Y}. "
                          "Contrate um plano e ative a chave com `/licenca ativar SUPX-XXXX-XXXX-XXXX`.",
                          **common)
        if left <= TRIAL_WARN_DAYS:
            return Status("teste", True, f"O teste grátis termina em {expires:%d/%m/%Y} ({left} dia(s)). "
                          "Contrate um plano para continuar.", **common)
        return Status("teste", True, f"Teste grátis até {expires:%d/%m/%Y} ({left} dia(s)).", **common)
    if left < -GRACE_DAYS:
        return Status("expirada", False, f"A licença venceu em {expires:%d/%m/%Y}. Renove para "
                      "voltar a usar banco, IA e equipe.", **common)
    if left < 0:
        return Status("tolerancia", True, f"⚠ A licença venceu em {expires:%d/%m/%Y}. Você tem "
                      f"mais {GRACE_DAYS + left} dia(s) de tolerância; depois, banco, IA e equipe "
                      "serão bloqueados. Renove a licença." + over, **common)
    if left <= WARN_DAYS:
        return Status("vencendo", True, f"A licença vence em {expires:%d/%m/%Y} ({left} dia(s)). "
                      "Providencie a renovação." + over, **common)
    return Status("ativa", True, f"Licença ativa até {expires:%d/%m/%Y}." + over, **common)


def blocked_reply(status: Status, command: str) -> str:
    return (f"🔒 `{command}` está bloqueado: {status.message}\n\n"
            "Continuam liberados: `/ajuda`, `/manual`, `/buscar`, `/nota`, `/licenca` e os "
            "demais comandos de consulta aos seus próprios dados.")


def activate(source: str, public_key: str | None = None, data_dir: Path = Path("data"),
             now: datetime | None = None) -> Status:
    """Confere o arquivo de licença e o copia para `data/licenca.json`."""
    if public_key is None:
        from core.license_key import PUBLIC_KEY as public_key
    if not public_key:
        raise LicenseError("esta é a versão livre do SupAux: não precisa de licença")
    path = Path(source.strip().strip('"'))
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise LicenseError(f"não foi possível ler o arquivo: {exc}") from exc
    verify(payload, public_key)
    target = Path(data_dir) / LICENSE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return evaluate(public_key, None, data_dir, now, env={})


def command(arg: str, status: Status, public_key: str | None = None,
            data_dir: Path = Path("data"), team_dir: Path | None = None) -> str:
    """`/licenca` (situação) e `/licenca ativar <arquivo>`."""
    verb, _, rest = arg.strip().partition(" ")
    if verb.lower() == "teste":
        from core import license_client

        try:
            new = license_client.start_trial(public_key, data_dir=data_dir, email=rest.strip())
        except LicenseError as exc:
            return f"⚠ {exc}."
        return "✅ Teste grátis liberado.\n\n" + report(new)
    if verb.lower() == "ativar":
        if not rest.strip():
            return ("Uso: `/licenca ativar <chave SUPX-XXXX-XXXX-XXXX>` ou "
                    "`/licenca ativar <caminho do arquivo licenca.json>`")
        from core import license_client

        try:
            if license_client.looks_like_key(rest):
                new = license_client.activate_online(rest, public_key, data_dir=data_dir)
            else:
                new = activate(rest, public_key, data_dir)
        except LicenseError as exc:
            return f"⚠ Licença não ativada: {exc}."
        return "✅ Licença ativada.\n\n" + report(new)
    if verb.lower() in ("renovar", "atualizar"):
        from core import license_client

        try:
            if verb.lower() == "atualizar":
                return "✅ Licença atualizada.\n\n" + report(
                    license_client.refresh_now(public_key, data_dir=data_dir))
            period = rest.strip().lower() or "anual"
            order = license_client.renewal_link(period, public_key, data_dir=data_dir)
        except LicenseError as exc:
            return f"⚠ {exc}."
        return (f"💳 Renovação **{period}**: R$ {order['valor']:.2f}.\n\n"
                f"[Pagar agora (Mercado Pago)]({order['link']})\n\n"
                "Depois de pagar, digite `/licenca atualizar` (ou espere: o SupAux renova sozinho "
                "ao abrir).")
    return report(status)


def report(status: Status) -> str:
    lines = ["## 🔑 Licença do SupAux", ""]
    if status.state == "livre":
        return "\n".join(lines + [status.message])
    icon = {"ativa": "✅", "vencendo": "⏳", "tolerancia": "⚠", "teste": "🧪"}.get(status.state, "🔒")
    lines.append(f"- **Situação:** {icon} {status.state.replace('_', ' ')}")
    if status.customer:
        lines.append(f"- **Cliente:** {status.customer}")
    if status.plan:
        lines.append(f"- **Plano:** {PLANS.get(status.plan, status.plan)}")
    if status.seats:
        lines.append(f"- **Analistas:** {status.seats_used} em uso (últimos {SEAT_WINDOW_DAYS} "
                     f"dias) de {status.seats} contratado(s)")
    if status.expires:
        lines.append(f"- **Validade:** {status.expires:%d/%m/%Y}")
    lines += ["", status.message]
    return "\n".join(lines)
