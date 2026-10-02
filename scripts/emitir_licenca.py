"""Ferramenta do FORNECEDOR: gera o par de chaves e emite licenças do SupAux.

    python scripts/emitir_licenca.py chaves  --saida minhas_chaves
        -> minhas_chaves.privada.txt  (SEGREDO: nunca vai para o repositório)
           minhas_chaves.publica.txt  (vai no build: variável SUPAUX_LICENSE_PUBLIC_KEY)

    python scripts/emitir_licenca.py emitir --chave minhas_chaves.privada.txt \\
        --cliente "Empresa X" --plano equipe --vagas 10 --validade 2027-06-30 --saida licenca.json

O cliente ativa com `/licenca ativar licenca.json` (ou a TI põe o arquivo na pasta da equipe).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import license as licensing  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chaves e licenças do SupAux (fornecedor).")
    sub = parser.add_subparsers(dest="acao", required=True)
    keys = sub.add_parser("chaves", help="gera o par de chaves")
    keys.add_argument("--saida", required=True, help="prefixo dos arquivos de saída")
    issue = sub.add_parser("emitir", help="emite uma licença assinada")
    issue.add_argument("--chave", required=True, help="arquivo com a chave privada")
    issue.add_argument("--cliente", required=True)
    issue.add_argument("--plano", required=True, choices=sorted(licensing.PLANS))
    issue.add_argument("--vagas", required=True, type=int)
    issue.add_argument("--validade", required=True, help="AAAA-MM-DD (último dia de uso)")
    issue.add_argument("--saida", default="licenca.json")
    opts = parser.parse_args(argv)

    if opts.acao == "chaves":
        private, public = licensing.generate_keys()
        base = Path(opts.saida)
        Path(f"{base}.privada.txt").write_text(private, encoding="utf-8")
        Path(f"{base}.publica.txt").write_text(public, encoding="utf-8")
        print(f"Chaves gravadas: {base}.privada.txt (SEGREDO) e {base}.publica.txt")
        return 0
    try:
        private = Path(opts.chave).read_text(encoding="utf-8").strip()
        payload = licensing.issue(private, opts.cliente, opts.plano, opts.vagas,
                                  date.fromisoformat(opts.validade))
    except (OSError, ValueError) as exc:
        print(f"ERRO: {exc}")
        return 1
    Path(opts.saida).write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                encoding="utf-8")
    print(f"Licença de {opts.cliente} ({opts.plano}, {opts.vagas} vaga(s)) até "
          f"{opts.validade} gravada em {opts.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
