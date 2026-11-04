"""Base de conhecimento viva: descobre as perguntas que o SupAux erra de novo e de novo.

Junta as avaliações 👎 de perguntas parecidas (`data/feedback.jsonl`) e, quando o mesmo problema
foi mal respondido várias vezes, aponta a lacuna: `/lacunas` lista, `/lacunas criar <nº>` monta um
rascunho de documento para você completar e mover para a base, e `/lacunas ignorar <nº>` encerra o
caso. Uma 👍 posterior para a mesma pergunta também encerra a lacuna sozinha. Tudo é local e sem IA:
a semelhança vem das palavras da pergunta.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from core import appdb, storage
from core.export import slugify

log = logging.getLogger(__name__)

STATE_FILE = Path("data/lacunas.json")
DRAFTS_DIR = Path("data/lacunas")
MIN_COUNT = 3  # 👎 em dias/ocasiões diferentes para virar lacuna
THRESHOLD = 0.5  # semelhança mínima entre duas perguntas (0 a 1)

STOPWORDS = frozenset("""
a o as os um uma uns umas de do da dos das em no na nos nas por para com sem sob sobre ate
e ou mas que se como qual quais quando onde quem porque pq ao aos aquele aquela isso isto esse
essa este esta ja nao sim mais muito muita pouco nem so tambem ser estar ter ficar fazer foi
esta estao tem tinha pode posso podem preciso precisa quero meu minha seu sua eu voce ele ela
cliente clientes erro problema duvida ajuda
""".split())


def _clean(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    words = []
    for word in re.findall(r"[a-z0-9]{3,}", plain):
        if word in STOPWORDS:
            continue
        words.append(word[:-1] if len(word) > 4 and word.endswith("s") else word)
    return words


def tokens(text: str, glossary=None) -> frozenset[str]:
    """Palavras que importam da pergunta: sem acento, sem palavras comuns, no singular.

    Com o glossário da base (`nf = nota fiscal = nfe`), os sinônimos entram juntos: "erro na NF" e
    "problema na nota fiscal" passam a ter palavras em comum."""
    words = set(_clean(text))
    if glossary is not None:
        from rag.retrieval import tokenize

        raw = tokenize(text)
        extra = [w for w in glossary.expand(raw) if w not in raw]
        words |= set(_clean(" ".join(extra)))
    return frozenset(words)


def similarity(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    jaccard = inter / len(a | b)
    smaller = min(len(a), len(b))
    containment = inter / smaller if smaller >= 3 else 0.0  # frase curta dentro de outra longa
    return max(jaccard, 0.8 * containment)


@dataclass
class Gap:
    question: str  # a mais recente das perguntas do grupo
    tokens: frozenset[str]
    members: list[dict] = field(default_factory=list)  # avaliações 👎 do grupo
    variants: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        """Ocasiões distintas: a mesma pergunta no mesmo dia conta uma vez só (não é pressão de ninguém)."""
        return len({(" ".join(sorted(tokens(m["pergunta"]))), str(m["quando"])[:10]) for m in self.members})

    @property
    def last(self) -> str:
        return max(str(m["quando"]) for m in self.members)

    @property
    def days(self) -> int:
        return len({str(m["quando"])[:10] for m in self.members})


class GapState:
    """Lacunas já encerradas (rascunho criado ou ignoradas) e quantas o usuário já foi avisado."""

    def __init__(self, path: Path = STATE_FILE, db=None):
        self.path = Path(path)
        self._db = None if db is False else (db or appdb.backend(self.path, STATE_FILE))
        data = None
        if self._db is not None:
            try:
                data = self._db.get_state("lacunas", {})
            except appdb.AppDbError as exc:
                log.warning("Lacunas do banco indisponíveis: %s", exc)
        if data is None:  # sem banco (ou fora do ar): o arquivo
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
        self.closed: list[dict] = data.get("encerradas", []) if isinstance(data, dict) else []
        self.notified: int = int(data.get("avisadas", 0)) if isinstance(data, dict) else 0

    def save(self) -> None:
        if self._db is not None:
            try:
                self._db.set_state("lacunas", {"encerradas": self.closed, "avisadas": self.notified})
                return
            except appdb.AppDbError as exc:
                log.warning("Lacunas gravadas em arquivo (banco indisponível): %s", exc)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"encerradas": self.closed, "avisadas": self.notified},
                                            ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def is_closed(self, gap_tokens: frozenset[str]) -> bool:
        return any(similarity(gap_tokens, frozenset(item.get("palavras", []))) >= THRESHOLD
                   for item in self.closed)

    def close(self, gap: Gap, reason: str, now: datetime | None = None) -> None:
        self.closed.append({"palavras": sorted(gap.tokens), "motivo": reason, "pergunta": gap.question[:200],
                            "quando": (now or datetime.now()).isoformat(timespec="seconds")})
        self.save()


@storage.importer("lacunas")
def import_file(db, data_dir: Path) -> int:
    path = data_dir / STATE_FILE.name
    if not storage.begin(db, path):
        return 0
    old = GapState(path, db=False)  # só o arquivo
    current = GapState(path, db=db)  # o que já está no banco
    known = {tuple(item.get("palavras", [])) for item in current.closed}
    added = [item for item in old.closed if tuple(item.get("palavras", [])) not in known]
    current.closed.extend(added)
    current.notified = max(current.notified, old.notified)
    current.save()
    storage.finish(db, path)
    return len(added)


def find_gaps(entries: list[dict], state: GapState | None = None, min_count: int = MIN_COUNT,
              threshold: float = THRESHOLD, glossary=None) -> list[Gap]:
    """Grupos de perguntas parecidas com 👎 repetido, as mais pedidas primeiro."""
    entries = sorted((e for e in entries if e.get("pergunta") and e.get("quando")),
                     key=lambda e: str(e["quando"]))
    groups: list[Gap] = []
    for entry in entries:
        if entry.get("avaliacao") != "negativa":
            continue
        words = tokens(entry["pergunta"], glossary)
        if not words:
            continue
        home = next((g for g in groups if any(similarity(words, tokens(m["pergunta"], glossary)) >= threshold
                                              for m in g.members)), None)
        if home is None:
            home = Gap(question="", tokens=frozenset())
            groups.append(home)
        home.members.append(entry)
        home.tokens |= words
    positives = [(tokens(e["pergunta"], glossary), str(e["quando"])) for e in entries if e.get("avaliacao") == "positiva"]
    gaps = []
    for group in groups:
        group.question = " ".join(str(group.members[-1]["pergunta"]).split())
        seen: list[str] = []
        for member in reversed(group.members):
            text = " ".join(str(member["pergunta"]).split())
            if text not in seen:
                seen.append(text)
        group.variants = seen
        if group.count < min_count:
            continue
        last = group.last
        if any(p_time > last and similarity(p_tokens, group.tokens) >= threshold for p_tokens, p_time in positives):
            continue  # alguém já recebeu uma boa resposta depois: a lacuna fechou sozinha
        if state is not None and state.is_closed(group.tokens):
            continue
        gaps.append(group)
    gaps.sort(key=lambda g: (g.count, g.last), reverse=True)
    return gaps


def report(gaps: list[Gap]) -> str:
    if not gaps:
        return ("📚 Nenhuma lacuna na base por enquanto: nenhuma pergunta recebeu 👎 "
                f"{MIN_COUNT} vezes ou mais sem melhora. Use 👍/👎 nas respostas para me ajudar a achar o que falta.")
    lines = [f"## 📚 Lacunas na base ({len(gaps)})", "",
             f"Perguntas parecidas que receberam 👎 pelo menos {MIN_COUNT} vezes, sem uma boa resposta depois.", "",
             "| Nº | Pergunta | 👎 | Dias | Último |", "|---|---|---|---|---|"]
    for number, gap in enumerate(gaps, 1):
        question = gap.question[:110].replace("|", "\\|")
        lines.append(f"| {number} | {question} | {gap.count} | {gap.days} | {gap.last[:10]} |")
    lines += ["", "- `/lacunas criar <nº> [título]`: monta um rascunho de documento para você completar.",
              "- `/lacunas ignorar <nº>`: encerra o caso (não é uma lacuna de verdade)."]
    return "\n".join(lines)


def create_draft(gap: Gap, kb_dir: str | Path, title: str = "", drafts_dir: Path = DRAFTS_DIR,
                 now: datetime | None = None) -> Path:
    """Rascunho em `data/lacunas/` (fora do índice de busca, para não poluir as respostas)."""
    now = now or datetime.now()
    title = " ".join(title.split()) or gap.question[:80]
    drafts_dir.mkdir(parents=True, exist_ok=True)
    base = f"{now:%Y-%m-%d}_{slugify(title) or 'lacuna'}"
    path, n = drafts_dir / f"{base}.md", 2
    while path.exists():
        path = drafts_dir / f"{base}_{n}.md"
        n += 1
    body = [f"# {title}", "",
            f"*Rascunho criado pelo SupAux em {now:%d/%m/%Y %H:%M}: esta pergunta recebeu 👎 {gap.count} vezes.*", "",
            f"> **Antes de usar:** escreva a solução abaixo, apague este aviso e mova o arquivo para `{kb_dir}` "
            "(ou para a pasta da equipe). Depois use `/reindexar`.", "", "## Problema", "", gap.question, ""]
    if len(gap.variants) > 1:
        body += ["Como as pessoas perguntaram:", ""] + [f"- {v[:200]}" for v in gap.variants[:8]] + [""]
    body += ["## Solução", "", "*(escreva aqui o passo a passo correto)*", ""]
    answers = []
    for member in reversed(gap.members):
        text = " ".join(str(member.get("resposta", "")).split())[:240]
        if text and text not in answers:
            answers.append(text)
    if answers:
        body += ["## Respostas que foram mal avaliadas (não repita)", ""] + [f"- {a}" for a in answers[:3]] + [""]
    path.write_text("\n".join(body), encoding="utf-8")
    return path


def command(arg: str, entries: list[dict], kb_dir: str | Path, state: GapState | None = None,
            drafts_dir: Path = DRAFTS_DIR, now: datetime | None = None, glossary=None) -> str:
    """`/lacunas`, `/lacunas criar <nº> [título]`, `/lacunas ignorar <nº>`."""
    state = state or GapState()
    gaps = find_gaps(entries, state, glossary=glossary)
    verb, _, rest = arg.strip().partition(" ")
    verb = verb.lower()
    if verb not in ("criar", "ignorar"):
        return report(gaps)
    number_text, _, title = rest.strip().partition(" ")
    if not number_text.isdigit() or not 1 <= int(number_text) <= len(gaps):
        return (f"⚠ Informe o número da lacuna (de 1 a {len(gaps)}): `/lacunas {verb} <nº>`."
                if gaps else "Não há lacunas abertas.")
    gap = gaps[int(number_text) - 1]
    if verb == "ignorar":
        state.close(gap, "ignorada", now)
        return f"✅ Lacuna {number_text} ignorada: “{gap.question[:80]}”."
    path = create_draft(gap, kb_dir, title, drafts_dir, now)
    state.close(gap, "rascunho", now)
    return (f"📝 Rascunho criado: `{path}`\n\nAbra, escreva a solução, mova para a base (`{kb_dir}`) e use "
            "`/reindexar`. Esta lacuna sai da lista.")


def notice(entries: list[dict], state: GapState | None = None, glossary=None) -> str:
    """Aviso de abertura: só quando surgiu lacuna nova desde a última vez (sem insistir)."""
    state = state or GapState()
    gaps = find_gaps(entries, state, glossary=glossary)
    fresh = len(gaps) > state.notified
    if len(gaps) != state.notified:
        state.notified = len(gaps)
        state.save()
    if not fresh:
        return ""
    return (f"📚 **{len(gaps)} lacuna(s) na base:** perguntas que receberam 👎 várias vezes. "
            "Digite `/lacunas` para ver e criar os documentos que faltam.")
