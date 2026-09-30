"""Leitura e gravação pontual de valores no arquivo `.env`.

Usado pelo assistente de primeiro uso para gravar a chave da OpenAI sem que o
usuário precise editar o arquivo à mão. Preserva comentários, a ordem e as
demais variáveis; se o `.env` não existir, parte do `.env.example`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def set_env_value(env_path: Path, key: str, value: str) -> None:
    """Define `key=value` no .env (substitui a linha existente ou acrescenta)."""
    if "\n" in value or "\r" in value:
        raise ValueError("o valor não pode conter quebras de linha")
    env_path = Path(env_path)
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    else:
        example = env_path.with_name(".env.example")
        lines = example.read_text(encoding="utf-8").splitlines() if example.exists() else []

    new_line = f"{key}={value}"
    for i, line in enumerate(lines):
        match = _LINE.match(line)
        if match and match.group(1) == key:
            lines[i] = new_line
            break
    else:
        lines.append(new_line)

    tmp = env_path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(env_path)
    os.environ[key] = value  # vale na hora, sem reiniciar o app


def get_env_value(env_path: Path, key: str) -> str:
    """Valor de `key` no .env (vazio se ausente). Não consulta o ambiente do processo."""
    try:
        lines = Path(env_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        match = _LINE.match(line)
        if match and match.group(1) == key:
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def mask_secret(value: str) -> str:
    """'sk-proj-abc...xyz9' -> 'sk-…xyz9' (para mostrar que há uma chave, sem revelá-la)."""
    if not value:
        return ""
    return f"{value[:3]}…{value[-4:]}" if len(value) > 10 else "…"
