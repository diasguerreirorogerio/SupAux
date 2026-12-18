"""Cópia dos SEUS dados do banco do SupAux em arquivos (backup e `/armazenamento exportar`).

Os arquivos saem no mesmo formato da pasta `data\\` antiga (`feedback.jsonl`, `lembretes.json`,
`conversas\\*.md`...), legíveis e editáveis. Servem para guardar, para conferir e para restaurar:
copiados para dentro de `data\\`, entram no banco sozinhos na próxima abertura (os mesmos
importadores do `/armazenamento migrar`).

Só vai o que é do analista (as próprias conversas, lembretes, avaliações, notas que ele escreveu...).
Não vão as consultas executadas (a auditoria fica no banco) nem a caixa de entrada.
"""
from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from core.export import slugify

log = logging.getLogger(__name__)

EXPORT_ROOT = Path("data/exportacoes")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def export_analyst(db, folder: Path) -> dict[str, int]:
    """Grava em `folder` os dados do analista `db.analyst`. Devolve {tipo: quantidade} (só o que tinha)."""
    me = db.analyst
    folder = Path(folder)
    done: dict[str, int] = {}

    rows = db.query("SELECT stem, texto FROM conversas WHERE analista = %s ORDER BY stem", (me,))
    for r in rows:
        if re.fullmatch(r"[\w-]+", r["stem"]):  # o nome vira arquivo: só o padrão do SupAux
            _write(folder / "conversas" / f"{r['stem']}.md", r["texto"])
    done["conversas"] = len(rows)

    rows = db.query("SELECT numero, quando, texto, repeticao, conversa FROM lembretes WHERE analista = %s "
                    "ORDER BY quando, numero", (me,))
    if rows:
        _write(folder / "lembretes.json", json.dumps(
            [{"id": r["numero"], "when": _iso(r["quando"]), "text": r["texto"], "repeat": r["repeticao"],
              "conversation": r["conversa"]} for r in rows], ensure_ascii=False, indent=1))
    done["lembretes"] = len(rows)

    rows = db.query("SELECT quando, avaliacao, pergunta, resposta FROM avaliacoes WHERE analista = %s "
                    "ORDER BY quando, id", (me,))
    if rows:
        _write(folder / "feedback.jsonl", _jsonl(
            [{"quando": _iso(r["quando"]), "avaliacao": r["avaliacao"], "pergunta": r["pergunta"],
              "resposta": r["resposta"]} for r in rows]))
    done["avaliações"] = len(rows)

    rows = db.query("SELECT quando, nota, comentario, conversa, cliente FROM satisfacao WHERE analista = %s "
                    "ORDER BY quando, id", (me,))
    if rows:
        _write(folder / "satisfacao.jsonl", _jsonl(
            [{"quando": _iso(r["quando"]), "nota": int(r["nota"]), "comentario": r["comentario"],
              "conversa": r["conversa"], "cliente": r["cliente"]} for r in rows]))
    done["notas de satisfação"] = len(rows)

    rows = db.query("SELECT quando, pergunta, fontes FROM uso_base WHERE analista = %s ORDER BY quando, id", (me,))
    if rows:
        _write(folder / "uso_base.jsonl", _jsonl(
            [{"quando": _iso(r["quando"]), "pergunta": r["pergunta"], "fontes": list(r["fontes"])} for r in rows]))
    done["uso da base"] = len(rows)

    rows = db.query("SELECT mes, entrada, saida, chamadas FROM uso_ia WHERE analista = %s ORDER BY mes", (me,))
    if rows:
        _write(folder / "usage.json", json.dumps(
            {r["mes"]: {"input_tokens": int(r["entrada"]), "output_tokens": int(r["saida"]),
                        "requests": int(r["chamadas"])} for r in rows}, indent=2))
    done["uso da IA"] = len(rows)

    rows = db.query("SELECT * FROM monitores WHERE analista = %s ORDER BY nome", (me,))
    if rows:
        _write(folder / "monitores.json", json.dumps(
            [{"name": r["nome"], "interval_min": r["intervalo_min"], "params": dict(r["params"]),
              "last_run": r["ultima_execucao"], "last_rows": r["ultimas_linhas"],
              "last_signature": r["assinatura"], "last_error": r["ultimo_erro"]} for r in rows],
            ensure_ascii=False, indent=1))
    done["monitores"] = len(rows)

    rows = db.query("SELECT nome, comando FROM atalhos WHERE analista = %s ORDER BY nome", (me,))
    if rows:
        _write(folder / "atalhos.txt", "".join(f"{r['nome']} = {r['comando']}\n" for r in rows))
    done["atalhos"] = len(rows)

    rows = db.query("SELECT chave, cliente, quando, texto FROM notas WHERE analista = %s "
                    "ORDER BY chave, quando, id", (me,))
    by_client: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_client[r["chave"]].append(r)
    for key, entries in by_client.items():
        lines = [f"# {entries[0]['cliente']}", ""]
        lines += [f"- **{r['quando']:%d/%m/%Y %H:%M}** — {r['texto']}" for r in entries]
        _write(folder / "notas" / f"{slugify(key) or 'cliente'}.md", "\n".join(lines) + "\n")
    done["notas"] = len(rows)

    gaps = db.get_state("lacunas")
    if gaps:
        _write(folder / "lacunas.json", json.dumps(gaps, ensure_ascii=False, indent=1))
        done["lacunas"] = len(gaps.get("encerradas", [])) if isinstance(gaps, dict) else 1

    return {k: v for k, v in done.items() if v}


def describe(done: dict[str, int]) -> str:
    if not done:
        return "nenhum dado seu no banco ainda"
    return ", ".join(f"{n} {kind}" for kind, n in done.items())


def export_command(db, now: datetime | None = None) -> str:
    """`/armazenamento exportar`: pasta nova em `data\\exportacoes\\`."""
    if db is None:
        return "Sem banco do SupAux ativo: seus dados já estão em arquivos na pasta `data\\`."
    now = now or datetime.now()
    folder = EXPORT_ROOT / f"banco_{db.analyst}_{now:%Y-%m-%d_%H%M%S}"
    done = export_analyst(db, folder)
    if not done:
        return "Você ainda não tem dados no banco do SupAux para exportar."
    return (f"📤 **Cópia dos seus dados do banco** salva em [{folder.name}]({folder.resolve().as_uri()}): "
            f"{describe(done)}.\n\nOs arquivos estão no formato da pasta `data\\`. Para restaurar em um banco "
            "vazio, copie o conteúdo para `data\\` e reabra o SupAux (ou use `/armazenamento migrar`).")
