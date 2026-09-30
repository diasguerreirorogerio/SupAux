"""Exporta o último resultado do banco para planilha (`/exportar`).

Os arquivos ficam em `data/exportacoes/`, no próprio computador, com os valores
completos (sem mascarar: a exportação não sai da máquina nem vai para a IA).
"""
from __future__ import annotations

import csv
import re
import unicodedata
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path

from tools.database_tools import QueryResult

EXPORT_DIR = Path("data/exportacoes")
FORMATS = ("xlsx", "csv")
_MAX_COL_WIDTH = 60


def slugify(label: str) -> str:
    """'Sessões do usuário!' -> 'sessoes_do_usuario' (nome de arquivo seguro)."""
    text = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return text[:40] or "consulta"


def _excel_value(value):
    """openpyxl aceita números, datas e texto; o resto vira texto."""
    if value is None or isinstance(value, (bool, int, float, Decimal, str)):
        return value
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, time):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if hasattr(value, "isoformat"):  # date
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(value))} bytes>"
    return str(value)


def _csv_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(value))} bytes>"
    return str(value)


def export_result(result: QueryResult, fmt: str = "xlsx", label: str = "consulta",
                  directory: Path = EXPORT_DIR, now: datetime | None = None) -> Path:
    fmt = fmt.lower().lstrip(".")
    if fmt not in FORMATS:
        raise ValueError(f"formato `{fmt}` não suportado (use {' ou '.join(FORMATS)}).")
    directory.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    path = directory / f"{stamp}_{slugify(label)}.{fmt}"
    n = 2
    while path.exists():
        path = directory / f"{stamp}_{slugify(label)}_{n}.{fmt}"
        n += 1
    if fmt == "csv":
        # utf-8-sig + ";" abre direto no Excel em português, com acentos
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh, delimiter=";")
            writer.writerow(result.columns)
            writer.writerows([_csv_value(v) for v in row] for row in result.rows)
    else:
        _write_xlsx(result, path, label)
    return path


def _write_xlsx(result: QueryResult, path: Path, label: str) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Resultado"
    ws.append(list(result.columns))
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in result.rows:
        ws.append([_excel_value(v) for v in row])
    ws.freeze_panes = "A2"
    for idx, name in enumerate(result.columns, start=1):
        width = max([len(str(name))] + [len(_csv_value(r[idx - 1])) for r in result.rows[:200]])
        ws.column_dimensions[ws.cell(1, idx).column_letter].width = min(width + 2, _MAX_COL_WIDTH)
    info = wb.create_sheet("Consulta")
    info.append(["Origem", label])
    info.append(["Exportado em", datetime.now().strftime("%d/%m/%Y %H:%M")])
    info.append(["Linhas", len(result.rows)])
    if result.truncated:
        info.append(["Aviso", "Resultado truncado pelo limite de linhas configurado."])
    info.column_dimensions["A"].width = 14
    info.column_dimensions["B"].width = 80
    wb.save(path)
