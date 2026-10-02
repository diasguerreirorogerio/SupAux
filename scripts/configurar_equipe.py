"""Liga este computador à pasta da equipe (usado pelo instalador) ou prepara a pasta.

    python scripts/configurar_equipe.py \\\\servidor\\SupAux          (cada computador)
    python scripts/configurar_equipe.py \\\\servidor\\SupAux --criar  (TI, uma vez)

Sem `--criar`: grava `SUPAUX_EQUIPE` no `.env`. Na próxima abertura o SupAux passa a
usar a pasta e aplica a `configuracao_padrao.json` da equipe, se existir.
Com `--criar`: cria a estrutura de pastas da equipe com um LEIA-ME para a TI.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.envfile import set_env_value  # noqa: E402
from core.team import DEFAULTS_FILE, ENV_TEAM_FOLDER, VERSION_FILE  # noqa: E402

SUBFOLDERS = ("base", "consultas", "modelos", "roteiros", "notas", "auditoria", "caixa", "licencas")
README = """Pasta da equipe do SupAux
=========================

Tudo aqui e opcional. Cada analista aponta o SupAux para esta pasta (o instalador faz
isso com: instalar.bat /equipe <esta pasta>).

base\\            documentos da base de conhecimento (PDF, Word, TXT, MD...) para todos
consultas\\       consultas SQL prontas (.sql), usadas com /rodar
modelos\\         respostas prontas para o cliente (.md), usadas com /modelo
roteiros\\        roteiros de diagnostico (.md), usados com /roteiro
notas\\           notas de clientes (/nota). O SupAux grava aqui sozinho.
auditoria\\       consultas executadas no banco por cada analista (somente o SQL).
caixa\\          atendimentos e lembretes enviados entre colegas (/passar, /lembrar-para).
licencas\\       vagas em uso: cada analista grava o proprio arquivo (licenca da empresa).
licenca.json     licenca do SupAux da empresa (se houver): vale para todos os analistas.
glossario.txt    sinonimos da busca (opcional)
atalhos.txt      atalhos de comando da equipe (opcional)
{versao}       1a linha: versao publicada (ex.: 0.38.0); demais linhas: mensagem
{padrao}  configuracoes da empresa: no SupAux, Configuracoes -> Exportar...

Permissoes sugeridas: analistas com leitura em tudo e escrita em notas\\, auditoria\\, caixa\\ e licencas\\;
somente a TI/coordenacao escreve no restante. Senhas NUNCA ficam aqui (ficam no .env
de cada computador).
""".format(versao=VERSION_FILE.ljust(15), padrao=DEFAULTS_FILE)


def create_structure(folder: Path) -> list[str]:
    created = []
    for sub in SUBFOLDERS:
        path = folder / sub
        if not path.exists():
            path.mkdir(parents=True)
            created.append(sub)
    readme = folder / "LEIA-ME.txt"
    if not readme.exists():
        readme.write_text(README, encoding="utf-8")
        created.append("LEIA-ME.txt")
    return created


def main(argv: list[str] | None = None, env_path: Path = ROOT / ".env") -> int:
    parser = argparse.ArgumentParser(description="Liga o SupAux à pasta da equipe.")
    parser.add_argument("pasta", help=r"pasta compartilhada, ex.: \\servidor\SupAux")
    parser.add_argument("--criar", action="store_true",
                        help="cria a estrutura da pasta da equipe (TI, uma vez)")
    opts = parser.parse_args(argv)
    folder = Path(opts.pasta.strip().strip('"'))
    if opts.criar:
        try:
            created = create_structure(folder)
        except OSError as exc:
            print(f"ERRO: nao foi possivel criar a estrutura em {folder}: {exc}")
            return 1
        print(f"Pasta da equipe pronta em {folder}"
              + (f" (criado: {', '.join(created)})" if created else " (ja existia)"))
        return 0
    set_env_value(env_path, ENV_TEAM_FOLDER, str(folder))
    print(f"Pasta da equipe gravada no .env: {folder}")
    try:
        reachable = folder.is_dir()
    except OSError:
        reachable = False
    if not reachable:
        print("AVISO: a pasta nao esta acessivel agora. Confira o caminho e a permissao;"
              " o SupAux tenta de novo a cada abertura.")
    elif (folder / DEFAULTS_FILE).exists():
        print(f"As configuracoes da equipe ({DEFAULTS_FILE}) serao aplicadas ao abrir o SupAux.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
