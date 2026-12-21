"""Acesso remoto pelo RGConnect (`/acessar`).

O identificador da máquina do cliente fica numa nota comum:

    /nota Padaria Silva | rgconnect: caixa01, servidor01
    /acessar Padaria Silva   -> confere se cada máquina responde e mostra o link que abre a
                                Área de Trabalho Remota (arquivo .rdp) já apontada para ela
    /acessar                 -> lista os clientes com máquina cadastrada

Nome sem ponto ganha o domínio do RGConnect (`caixa01` -> `caixa01.rgconnect.internal`);
também valem o IP da rede (100.64.x.x) e o nome completo. O SupAux não guarda senha nem
conecta sozinho: o analista clica no link e o Windows pede usuário e senha.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from pathlib import Path

from core.export import slugify

RDP_DIR = Path("data/rgconnect")
DEFAULT_DOMAIN = "rgconnect.internal"
RDP_PORT = 3389
MAX_MACHINES = 5

# "rede rgconnect: Padaria Centro" é o nome da rede (loja caiu), não máquina
_MARK = re.compile(r"(?<!rede )(?<!rede do )(?<!rede no )\brg\s*connect\b\s*[:=]?\s*(.+)", re.IGNORECASE)
_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")

USAGE = ("Uso: `/acessar <cliente>`. Cadastre a máquina numa nota: "
         "`/nota Padaria Silva | rgconnect: caixa01` (vale o nome no RGConnect ou o IP 100.64.x.x).")


def valid_host(token: str) -> bool:
    """Só nome de máquina (letras, números, hífen e pontos) ou IP: vai para um arquivo .rdp."""
    if not token or len(token) > 253:
        return False
    try:
        ipaddress.ip_address(token)
        return True
    except ValueError:
        pass
    return all(_LABEL.match(part) for part in token.split("."))


def normalize(token: str, domain: str = DEFAULT_DOMAIN) -> str:
    """`caixa01` -> `caixa01.rgconnect.internal`; IP e nome com ponto ficam como estão."""
    token = token.strip().rstrip(".").lower()
    try:
        ipaddress.ip_address(token)
        return token
    except ValueError:
        pass
    domain = (domain or "").strip().strip(".").lower()
    if "." in token or not domain or not valid_host(domain):
        return token
    return f"{token}.{domain}"


def machines_in(texts: list[str], domain: str = DEFAULT_DOMAIN) -> list[str]:
    """Máquinas citadas em notas `rgconnect: ...`, das notas mais recentes para as antigas."""
    found: list[str] = []
    for text in reversed(texts):
        for line in text.splitlines():
            match = _MARK.search(line)
            if not match:
                continue
            rest = re.sub(r"\([^)]*\)", " ", match.group(1))
            for token in re.split(r"[\s,;]+", rest):
                token = token.strip("`*_.").lower()
                if not valid_host(token) or token in ("e", "ou"):
                    continue
                host = normalize(token, domain)
                if host not in found:
                    found.append(host)
    return found[:MAX_MACHINES]


def probe(host: str, port: int = RDP_PORT, timeout: float = 3.0) -> tuple[bool | None, str]:
    """(True, ...) respondeu; (False, ...) não respondeu; (None, ...) o nome nem foi encontrado."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, f"respondeu na porta {port} (Área de Trabalho Remota)"
    except socket.gaierror:
        return None, ("nome não encontrado: confira se o RGConnect está ligado neste computador "
                      "e se o nome está certo no painel")
    except OSError:
        return False, (f"não respondeu na porta {port}: a máquina pode estar desligada, sem o RGConnect "
                       "ligado, sem a Área de Trabalho Remota ativada ou com o firewall do Windows "
                       "bloqueando a rede 100.64.0.0/10")


def rdp_file(host: str, folder: Path = RDP_DIR) -> Path:
    """Arquivo .rdp que abre o `mstsc` já apontado para a máquina (pede usuário e senha)."""
    if not valid_host(host):
        raise ValueError(f"nome de máquina inválido: {host!r}")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slugify(host) or 'maquina'}.rdp"
    path.write_bytes((f"full address:s:{host}\r\nprompt for credentials:i:1\r\n"
                      "screen mode id:i:2\r\nauthentication level:i:2\r\n").encode("ascii"))
    return path


def report(client: str, hosts: list[str], panel_url: str = "", folder: Path = RDP_DIR,
           check=None) -> str:
    check = check or probe
    if not hosts:
        return (f"Nenhuma máquina do RGConnect cadastrada para **{client}**. Cadastre com "
                f"`/nota {client} | rgconnect: caixa01` (nome no RGConnect ou IP 100.64.x.x).")
    lines = [f"🖥 **Acesso remoto a {client}** pelo RGConnect:", ""]
    for host in hosts:
        ok, detail = check(host)
        mark = {True: "🟢", False: "🔴", None: "⚪"}[ok]
        link = f"[abrir Área de Trabalho Remota]({rdp_file(host, folder).resolve().as_uri()})"
        lines.append(f"- {mark} `{host}`: {detail}. {link}")
    lines += ["", "*O Windows pede usuário e senha da máquina do cliente; o SupAux não guarda senha. "
              f"Para AnyDesk ou VNC, use o mesmo endereço. Teste rápido no terminal: `ping {hosts[0]}`.*"]
    if panel_url:
        lines.append(f"Painel do RGConnect: {panel_url}")
    return "\n".join(lines)


def catalog(clients: list[tuple[str, list[str]]]) -> str:
    rows = [(name, hosts) for name, hosts in clients if hosts]
    if not rows:
        return "Nenhum cliente com máquina do RGConnect cadastrada. " + USAGE
    lines = ["| Cliente | Máquinas |", "|---|---|"]
    for name, hosts in sorted(rows, key=lambda r: r[0].lower()):
        lines.append(f"| {name.replace('|', '/')} | {', '.join(f'`{h}`' for h in hosts)} |")
    return "\n".join(lines) + "\n\nAbra uma com `/acessar <cliente>`."


def panel_link(url: str) -> str:
    """Só http(s): o endereço do painel vira link clicável na resposta."""
    url = (url or "").strip()
    return url if re.match(r"^https?://[^\s<>()]+$", url) else ""
