"""Implantação por cliente (`/implantacao`): lista de passos e o progresso de cada cliente.

    /implantacao                              clientes em implantação, com o progresso e o próximo passo
    /implantacao Padaria Silva começar        começa com a lista de passos da equipe
    /implantacao Padaria Silva                os passos do cliente (✓ feitos, quem fez e quando)
    /implantacao Padaria Silva feito 3 4      marca os passos 3 e 4 (`desfazer 3` desmarca)
    /implantacao Padaria Silva remover        tira o cliente da lista
    /implantacao modelo                       a lista de passos usada para os clientes novos

A lista de passos vem do arquivo `implantacao.txt` da pasta da equipe (um passo por linha; `#` é
comentário), ou de `data/implantacao.txt`, ou da lista padrão do SupAux. Cada cliente guarda a lista
do dia em que começou: mudar o arquivo vale para as próximas implantações.

O progresso é da equipe: fica no banco do SupAux, na pasta da equipe (`implantacoes.json`) ou em
`data/implantacoes.json`. Quando o último passo é marcado, uma nota do cliente registra a conclusão.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path

from core import notes

log = logging.getLogger(__name__)

TEMPLATE_NAME = "implantacao.txt"
LOCAL_TEMPLATE = Path("data") / TEMPLATE_NAME
FILE_NAME = "implantacoes.json"
LOCAL_FILE = Path("data") / FILE_NAME
STATE_KEY = "implantacoes"
TEAM_ANALYST = ""
MAX_STEPS = 60
DEFAULT_STEPS = [
    "Contrato assinado e dados do cliente cadastrados",
    "Certificado digital instalado e com a validade anotada (/certificados)",
    "Servidor e banco de dados instalados, com backup configurado",
    "Sistema instalado no servidor e nos caixas",
    "Cadastro de produtos, clientes e fornecedores importado",
    "Tributação conferida com o contador (CST/CSOSN, NCM, CFOP)",
    "Impressoras, balança e leitor configurados",
    "NF-e e NFC-e emitidas em homologação",
    "NFC-e em produção (CSC cadastrado) e primeira nota autorizada",
    "TEF / pinpad configurado e venda de teste feita",
    "Acesso remoto (RGConnect) instalado e anotado no /acessar",
    "Treinamento dos usuários",
    "Acompanhamento da primeira semana",
]
USAGE = ("Uso: `/implantacao Padaria Silva começar`, `/implantacao Padaria Silva` (passos), "
         "`/implantacao Padaria Silva feito 3 4` (`desfazer 3`), `/implantacao Padaria Silva remover`, "
         "`/implantacao modelo` e `/implantacao` (todos).")
_START = ("começar", "comecar", "iniciar", "abrir")
_DONE = ("feito", "feitos", "ok", "concluido", "concluído", "marcar")
_UNDO = ("desfazer", "desmarcar", "voltar")
_REMOVE = ("remover", "apagar", "cancelar")


def template(files: list[Path | None]) -> tuple[list[str], str]:
    """(passos, de onde vieram): o primeiro arquivo que existir, senão a lista padrão."""
    for path in files:
        if path is None:
            continue
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("Lista de implantação ilegível (%s): %s", path, exc)
            continue
        steps = [re.sub(r"^\s*(?:\d+[.)-]\s*|[-*]\s*)", "", s).strip() for s in lines]
        steps = [s for s in steps if s and not s.startswith("#")][:MAX_STEPS]
        if steps:
            return steps, str(path)
    return list(DEFAULT_STEPS), "lista padrão do SupAux"


class Store:
    def __init__(self, db=None, team_dir: Path | None = None, local: Path = LOCAL_FILE) -> None:
        self.db = db
        self.path = Path(team_dir) / FILE_NAME if team_dir else local

    def load(self) -> dict[str, dict]:
        """{chave do cliente: {"cliente", "passos", "feitos": {"3": "18/12 ana"}, "inicio", "fim"}}"""
        if self.db is not None:
            from core import appdb

            try:
                raw = self.db.get_state(STATE_KEY, {}, analyst=TEAM_ANALYST)
            except appdb.AppDbError as exc:
                log.warning("Implantações: banco do SupAux fora (%s)", exc)
                raw = {}
        else:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                raw = {}
            except (OSError, ValueError) as exc:
                log.warning("Implantações ilegíveis (%s): %s", self.path, exc)
                raw = {}
        out = {}
        for key, item in (raw.items() if isinstance(raw, dict) else []):
            if isinstance(item, dict) and isinstance(item.get("passos"), list):
                item.setdefault("feitos", {})
                item.setdefault("cliente", key)
                out[key] = item
        return out

    def save(self, data: dict[str, dict]) -> None:
        if self.db is not None:
            self.db.set_state(STATE_KEY, data, analyst=TEAM_ANALYST)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)


def _bar(done: int, total: int, size: int = 10) -> str:
    filled = round(size * done / total) if total else 0
    return "▰" * filled + "▱" * (size - filled)


def progress(item: dict) -> tuple[int, int, str]:
    """(feitos, total, próximo passo ou '')."""
    steps, done = item["passos"], item["feitos"]
    pending = [s for n, s in enumerate(steps, 1) if str(n) not in done]
    return len(steps) - len(pending), len(steps), pending[0] if pending else ""


def client_line(data: dict[str, dict], client: str) -> str:
    item = data.get(notes._fold(client))
    if not item:
        return ""
    done, total, nxt = progress(item)
    if not nxt:
        return f"🧩 **Implantação:** concluída ({total} passos{', em ' + item['fim'] if item.get('fim') else ''})."
    return f"🧩 **Implantação:** {done} de {total} ({round(100 * done / total)}%); próximo: {nxt}."


def _numbers(words: list[str]) -> list[int]:
    out = []
    for word in words:
        for part in re.split(r"[,;]", word):
            span = re.fullmatch(r"(\d{1,2})-(\d{1,2})", part)
            if span:
                out += list(range(int(span.group(1)), int(span.group(2)) + 1))
            elif part.isdigit():
                out.append(int(part))
    return out


def _checklist(item: dict) -> str:
    done, total, nxt = progress(item)
    head = (f"🧩 **Implantação de {item['cliente']}**: {done} de {total} {_bar(done, total)} "
            f"{round(100 * done / total)}%" + (f" · começou em {item['inicio']}" if item.get("inicio") else ""))
    lines = [head, ""]
    for n, step in enumerate(item["passos"], 1):
        mark = item["feitos"].get(str(n))
        lines.append(f"{n}. {'✅' if mark else '⬜'} {step}" + (f" *({mark})*" if mark else ""))
    lines += ["", f"Marque com `/implantacao {item['cliente']} feito <nº>`." if nxt
              else f"✅ Concluída{' em ' + item['fim'] if item.get('fim') else ''}."]
    return "\n".join(lines)


def command(arg: str, store: Store, me: str, book: notes.NoteBook | None = None,
            template_files: list[Path | None] | None = None, now: datetime | None = None) -> str:
    now = now or datetime.now()
    stamp = f"{now:%d/%m/%Y} {me}"
    words = arg.split()
    data = store.load()
    if not words:
        if not data:
            return "Nenhum cliente em implantação.\n\n" + USAGE
        running = sorted((i for i in data.values() if progress(i)[2]), key=lambda i: progress(i)[0] / progress(i)[1])
        finished = [i for i in data.values() if not progress(i)[2]]
        lines = [f"🧩 **Implantações** ({len(running)} em andamento, {len(finished)} concluída(s))", ""]
        if running:
            lines += ["| Cliente | Progresso | Próximo passo |", "|---|---|---|"]
            for i in running:
                done, total, nxt = progress(i)
                lines.append(f"| {i['cliente'].replace('|', '/')} | {_bar(done, total)} {done}/{total} | "
                             f"{nxt.replace('|', '/')} |")
        if finished:
            lines += ["", "**Concluídas:** " + ", ".join(
                f"{i['cliente']}" + (f" ({i['fim']})" if i.get("fim") else "") for i in finished)]
        return "\n".join(lines)
    if notes._fold(words[0]) in ("modelo", "passos", "lista"):
        steps, source = template(template_files or [])
        lines = [f"**Passos de implantação** (de {source}):", ""] + [f"{n}. {s}" for n, s in enumerate(steps, 1)]
        lines += ["", "Para mudar para a equipe toda, crie `implantacao.txt` na pasta da equipe, um passo por linha. "
                  "Vale para as implantações que começarem depois."]
        return "\n".join(lines)
    # separa o cliente da ação: a ação é a primeira palavra conhecida
    actions = _START + _DONE + _UNDO + _REMOVE
    at = next((n for n, w in enumerate(words) if notes._fold(w) in {notes._fold(a) for a in actions} and n > 0), None)
    name = " ".join(words[:at] if at is not None else words).strip(" |")
    action = notes._fold(words[at]) if at is not None else ""
    rest = words[at + 1:] if at is not None else []
    if book is not None:
        known = book.names()
        match = [n for n in known if notes._fold(n) == notes._fold(name)] or notes.find_clients(name, known, limit=1)
        name = match[0] if match else name
    if not name:
        return USAGE
    key = notes._fold(name)
    item = data.get(key)
    if action in {notes._fold(a) for a in _START}:
        if item and progress(item)[2]:
            return f"**{item['cliente']}** já está em implantação.\n\n" + _checklist(item)
        steps, source = template(template_files or [])
        data[key] = {"cliente": name, "passos": steps, "feitos": {}, "inicio": f"{now:%d/%m/%Y}"}
        problem = _save(store, data)
        return problem or (f"🧩 Implantação de **{name}** começou com {len(steps)} passos (de {source}).\n\n"
                           + _checklist(data[key]))
    if item is None:
        return f"**{name}** não está em implantação. Comece com `/implantacao {name} começar`."
    if not action:
        return _checklist(item)
    if action in {notes._fold(a) for a in _REMOVE}:
        data.pop(key)
        return _save(store, data) or f"🧩 **{item['cliente']}** saiu da lista de implantações."
    numbers = _numbers(rest)
    if not numbers:
        return f"Diga o número do passo: `/implantacao {item['cliente']} feito 3`."
    wrong = [n for n in numbers if not 1 <= n <= len(item["passos"])]
    if wrong:
        return f"⚠ A implantação de {item['cliente']} tem os passos 1 a {len(item['passos'])}: não existe {wrong[0]}."
    was_running = bool(progress(item)[2])
    for n in numbers:
        if action in {notes._fold(a) for a in _UNDO}:
            item["feitos"].pop(str(n), None)
        else:
            item["feitos"][str(n)] = stamp
    done, total, nxt = progress(item)
    finished_now = was_running and not nxt
    item["fim"] = f"{now:%d/%m/%Y}" if not nxt else ""
    problem = _save(store, data)
    if problem:
        return problem
    if finished_now and book is not None:
        book.add(f"{item['cliente']} | implantação concluída ({total} passos, de {item.get('inicio', '?')} a "
                 f"{now:%d/%m/%Y})")
    if finished_now:
        return f"🎉 Implantação de **{item['cliente']}** concluída: {total} de {total} passos. Ficou anotado no cliente."
    return _checklist(item)


def _save(store: Store, data: dict[str, dict]) -> str:
    try:
        store.save(data)
    except Exception as exc:  # noqa: BLE001 - pasta ou banco fora: mostra no chat
        return f"⚠ Não foi possível gravar a implantação: {exc}"
    return ""
