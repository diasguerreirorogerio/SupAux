"""Gera o site do SupAux (pasta `site/`): páginas estáticas + vitrine de planos + painel do cliente.

    python scripts/gerar_site.py          # reescreve site/**/index.html
    python scripts/gerar_site.py --conferir   # só confere se o site está em dia (CI)

O servidor de licenças (`python -m servidor_licencas`) serve esta pasta junto com a API; o
manual vem de `docs/manual` em `/manual/`. Textos e menu ficam aqui (uma fonte só); o visual
está em `site/style.css`, o comportamento em `site/app.js` e os endereços em `site/config.js`.
"""
from __future__ import annotations

import argparse
import sys
import re
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SITE = ROOT / "site"
LEGAL = ROOT / "docs" / "legal"

NAV = [("/", "Início"), ("/recursos/", "Recursos"), ("/equipe/", "Em equipe"),
       ("/seguranca/", "Segurança"), ("/planos/", "Planos"), ("/baixar/", "Baixar"),
       ("/manual/", "Manual")]

LAYOUT = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{description}">
<link rel="stylesheet" href="/style.css">
<link rel="icon" href="/favicon.ico">
</head>
<body{body_attrs}>
<header class="top"><div class="wrap bar">
<a class="brand" href="/">SupAux</a>
<nav aria-label="Principal">{nav}</nav>
<a class="btn small" href="/conta/">Minha conta</a>
</div></header>
<main>
{body}
</main>
<footer><div class="wrap">
<p>SupAux · suporte técnico com consulta segura ao banco de dados.</p>
<p><a href="/termos/">Termos de uso</a> · <a href="/privacidade/">Política de privacidade</a></p>
<p class="muted" id="contact"></p>
</div></footer>
<script src="/config.js"></script>
<script src="/app.js"></script>
</body>
</html>
"""


def nav_html(current: str) -> str:
    links = []
    for href, label in NAV:
        mark = ' aria-current="page"' if href == current else ""
        links.append(f'<a href="{href}"{mark}>{label}</a>')
    return "".join(links)


PAGES: dict[str, dict] = {}


def _inline(text: str) -> str:
    """Negrito (**x**), código (`x`) e marcas [DEFINIR: …]; HTML já escrito entre <span> é preservado."""
    spans: list[str] = []

    def keep(match: re.Match) -> str:
        spans.append(match.group(0))
        return f"\x00{len(spans) - 1}\x00"

    text = re.sub(r'<span data-empresa="[A-Za-z]+">.*?</span>', keep, text)
    out = escape(text, quote=False)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\[DEFINIR:[^\]]*\]", lambda m: f'<mark class="definir">{m.group(0)}</mark>', out)
    return re.sub(r"\x00(\d+)\x00", lambda m: re.sub(r"\[DEFINIR:[^\]]*\]", lambda d: f'<mark class="definir">{d.group(0)}</mark>', spans[int(m.group(1))]), out)


def markdown_to_html(text: str) -> str:
    """Subconjunto de Markdown dos textos jurídicos: títulos (#, ##), parágrafos, listas (-) e citação (>)."""
    blocks, para, items, quote = [], [], [], []

    def flush() -> None:
        if para:
            blocks.append(f"<p>{_inline(' '.join(para))}</p>")
        if items:
            blocks.append("<ul>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + "</ul>")
        if quote:
            blocks.append(f"<blockquote>{_inline(' '.join(quote))}</blockquote>")
        para.clear(), items.clear(), quote.clear()

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            flush()
        elif stripped.startswith("## "):
            flush()
            blocks.append(f"<h2>{_inline(stripped[3:])}</h2>")
        elif stripped.startswith("# "):
            flush()
            blocks.append(f"<h1>{_inline(stripped[2:])}</h1>")
        elif stripped.startswith("- "):
            if para or quote:
                flush()
            items.append(stripped[2:])
        elif stripped.startswith("> "):
            if para or items:
                flush()
            quote.append(stripped[2:])
        else:
            if items or quote:
                flush()
            para.append(stripped)
    flush()
    return "\n".join(blocks)


def page(path: str, title: str, description: str, body: str, body_attrs: str = "") -> None:
    PAGES[path] = {"title": title, "description": description, "body": body, "attrs": body_attrs}


page("/", "SupAux — suporte técnico com consulta segura ao banco",
     "O assistente de suporte técnico que fica na bandeja do Windows: responde pela sua base de conhecimento e consulta o banco só em leitura.",
     """<section class="hero"><div class="wrap">
<h1>O suporte técnico que consulta o banco <em>sem poder alterar nada</em></h1>
<p class="lead">O SupAux fica na bandeja do Windows. Pergunte em português, e ele responde pela sua base de conhecimento, executa consultas de diagnóstico no PostgreSQL <b>somente leitura</b> e ajuda a registrar o atendimento. Funciona até sem internet e sem chave de IA.</p>
<p class="cta"><a class="btn" href="/planos/">Ver planos</a> <a class="btn ghost" href="/baixar/">Baixar</a></p>
<figure class="shot"><img src="/manual/img/03_pergunta.png" alt="Conversa no SupAux: o analista descreve o problema e recebe o passo a passo com as fontes" width="480"></figure>
</div></section>
<section class="wrap grid3">
<article class="card"><h2>Banco só em leitura</h2><p>Todo comando SQL é analisado antes de rodar e qualquer escrita é bloqueada. O usuário do banco também é só de leitura: duas camadas de proteção.</p></article>
<article class="card"><h2>Responde pela sua base</h2><p>Manuais, notas de versão e scripts ficam numa pasta sua. A busca funciona offline; com IA, as respostas citam as fontes.</p></article>
<article class="card"><h2>Feito para equipes</h2><p>Pasta compartilhada na rede, configuração central, atendimentos passados entre colegas e painel do gestor, sem servidor próprio.</p></article>
</section>
<section class="wrap">
<h2>Como funciona</h2>
<ol class="steps">
<li><b>Instale</b> em cada computador (com ou sem Python) e aponte para a pasta da equipe.</li>
<li><b>Pergunte</b> pelo atalho do teclado. O chat entende perguntas livres e comandos como <code>/sql</code>, <code>/buscar</code> e <code>/nota</code>.</li>
<li><b>Resolva</b> com a resposta, a consulta e o resumo do atendimento, e registre tudo para o próximo colega.</li>
</ol>
</section>""")

page("/recursos/", "Recursos — SupAux", "Tudo o que o SupAux faz: base de conhecimento, banco de dados, atendimento, e-mail e chamados, relatórios.",
     """<section class="wrap prose">
<h1>Recursos</h1>
<h2>Base de conhecimento e busca</h2>
<p>Busca em PDFs, Word, planilhas e textos da sua pasta, com glossário de sinônimos (NF = nota fiscal). <code>/procurar</code> varre base, conversas, notas, consultas, modelos e roteiros de uma vez.</p>
<h2>Banco de dados (PostgreSQL)</h2>
<ul><li><code>/sql</code> executa consultas de leitura, com limite de linhas e de tempo.</li>
<li><code>/explicar-sql</code> explica o que a consulta faz e avisa sobre lentidão.</li>
<li><code>/saude-banco</code> mostra o que está lento ou travado; <code>/onde-esta</code> acha um valor no banco.</li>
<li>Vários bancos (produção, homologação) com troca rápida por <code>/banco</code>.</li></ul>
<h2>Atendimento</h2>
<ul><li>Notas por cliente, modelos de resposta, roteiros de diagnóstico e lembretes.</li>
<li><code>/resumo</code> e <code>/para-cliente</code> montam o resumo e reescrevem a resposta em linguagem clara.</li>
<li>E-mail e abertura de chamado no seu sistema, sempre com confirmação antes de enviar.</li></ul>
<h2>Funciona sem IA</h2>
<p>Sem chave da OpenAI ou sem crédito, o SupAux segue buscando na base e executando comandos. Também aceita servidores de IA da sua empresa (Azure, Ollama, LM Studio).</p>
<h2>Relatórios</h2>
<p>Painel do dia, perguntas frequentes e relatório do mês, com exportação para o Excel.</p>
<p><a class="btn" href="/manual/">Ver o manual completo</a></p>
</section>""")

page("/equipe/", "Em equipe — SupAux", "Como várias pessoas usam o SupAux: pasta compartilhada, identificação por usuário, atendimentos passados entre colegas.",
     """<section class="wrap prose">
<h1>Usando em equipe</h1>
<p>Cada analista usa o SupAux no próprio computador, e o que é da equipe fica numa <b>pasta de rede</b> que a TI cria uma vez. Não há servidor para manter.</p>
<h2>Como cada pessoa é identificada</h2>
<p>Pelo usuário do Windows (ou por um nome definido no <code>.env</code>) e pelo nome do computador. Cada pessoa grava só nos próprios arquivos, então ninguém sobrescreve o trabalho do outro.</p>
<h2>O que a equipe compartilha</h2>
<ul><li>Base de conhecimento, consultas prontas, modelos de resposta e roteiros.</li>
<li>Notas de clientes: você vê as notas dos colegas, com o nome do autor.</li>
<li><code>/passar</code> entrega o atendimento a um colega, com resumo e recado; <code>/lembrar-para</code> cria um lembrete no computador dele.</li>
<li>Configuração padrão da empresa, aplicada sozinha em todos, e aviso de nova versão.</li></ul>
<h2>Para o gestor</h2>
<p><code>/painel-equipe</code> mostra por analista as consultas ao banco, erros, tempo médio e notas, e <code>/consultas-executadas equipe</code> lista a auditoria de tudo o que rodou no banco.</p>
<p><a class="btn" href="/planos/">Ver planos por analista</a></p>
</section>""")

page("/seguranca/", "Segurança e LGPD — SupAux", "Banco só em leitura, mascaramento de dados pessoais, auditoria e retenção.",
     """<section class="wrap prose">
<h1>Segurança e LGPD</h1>
<h2>O banco não pode ser alterado</h2>
<p>Duas camadas: o SupAux analisa cada comando e bloqueia qualquer escrita, e a TI cria um usuário PostgreSQL só de leitura, que é a garantia final. Resultados de consultas nunca são gravados.</p>
<h2>Dados pessoais protegidos</h2>
<p>CPF, CNPJ, e-mail, telefone e cartão são mascarados antes de qualquer texto ir para a IA (opção ligada por padrão).</p>
<h2>Auditoria</h2>
<p>Cada consulta ao banco, feita à mão ou pela IA, fica registrada com analista, computador, banco, linhas e tempo. Só o SQL é guardado, nunca o resultado.</p>
<h2>Retenção</h2>
<p>A empresa define por quantos dias manter conversas, auditoria e itens lidos da caixa. Cada analista apaga só o que é seu.</p>
<h2>Senhas e chaves</h2>
<p>Ficam só no <code>.env</code> de cada computador, nunca na pasta da equipe, em backups ou exportações.</p>
<h2>Pagamento</h2>
<p>O pagamento é feito no ambiente do Mercado Pago. Este site nunca vê nem guarda dados de cartão.</p>
</section>""")

page("/planos/", "Planos — SupAux", "Planos do SupAux por analista, mensal ou anual, com pagamento por Pix, boleto ou cartão.",
     """<section class="wrap">
<h1>Planos</h1>
<p class="lead">Você paga por analista que usa o SupAux, por mês ou por ano. Pix, boleto ou cartão, pelo Mercado Pago. A licença chega assim que o pagamento é confirmado.</p>
<div id="plans" class="grid3" aria-live="polite"><p class="muted">Carregando os planos…</p></div>
<form id="buy" class="card form" hidden>
<h2>Contratar</h2>
<label>Empresa <input name="cliente" required maxlength="120" autocomplete="organization"></label>
<label>E-mail do responsável <input name="email" type="email" required maxlength="200" autocomplete="email"></label>
<label>Plano <select name="plano" required></select></label>
<label>Número de analistas <input name="vagas" type="number" min="1" max="1000" value="3" required></label>
<label>Período <select name="periodo" required><option value="anual">Anual</option><option value="mensal">Mensal</option></select></label>
<p class="total" id="total" aria-live="polite"></p>
<button class="btn" type="submit">Ir para o pagamento</button>
<p class="error" id="buy-error" role="alert" hidden></p>
</form>
<p class="muted">Já é cliente? <a href="/conta/">Entre na sua conta</a> para renovar.</p>
</section>""", ' data-page="planos"')

page("/retorno/", "Pagamento — SupAux", "Acompanhe a confirmação do seu pagamento.",
     """<section class="wrap narrow">
<h1>Seu pagamento</h1>
<div id="status" class="card" aria-live="polite"><p>Confirmando o pagamento…</p></div>
<p class="muted">A confirmação do Pix e do cartão costuma ser imediata; o boleto leva até 2 dias úteis. Você pode fechar esta página e voltar depois pelo mesmo endereço.</p>
</section>""", ' data-page="retorno"')

page("/baixar/", "Baixar — SupAux", "Baixe o SupAux para Windows e veja como instalar.",
     """<section class="wrap prose">
<h1>Baixar o SupAux</h1>
<p><a class="btn" id="download" href="/manual/">Baixar para Windows</a></p>
<h2>Instalação</h2>
<ol><li>Extraia o <code>.zip</code> numa pasta (por exemplo <code>C:\\SupAux</code>).</li>
<li>Crie o arquivo <code>.env</code> ao lado do <code>SupAux.exe</code> a partir do <code>.env.example</code> (senha do banco e, se quiser IA, a chave).</li>
<li>Abra o <code>SupAux.exe</code>. O ícone aparece na bandeja do sistema.</li>
<li>Para experimentar sem compromisso, digite <code>/licenca teste</code>: libera <b>14 dias grátis</b>, uma vez por computador. Já tem uma chave? Use <code>/licenca ativar SUPX-XXXX-XXXX-XXXX</code>.</li></ol>
<p>Para toda a equipe, a TI pode instalar com a pasta compartilhada já configurada. O passo a passo está no manual, no capítulo de implantação.</p>
<p><a class="btn ghost" href="/manual/">Abrir o manual</a></p>
</section>""", ' data-page="baixar"')

page("/conta/", "Minha conta — SupAux", "Veja sua licença, renove e pague.",
     """<section class="wrap narrow" id="account">
<h1>Minha conta</h1>
<form id="login" class="card form">
<p>Entre com a chave da licença e o e-mail cadastrado na compra.</p>
<label>Chave da licença <input name="chave" required placeholder="SUPX-XXXX-XXXX-XXXX" autocomplete="off" spellcheck="false"></label>
<label>E-mail <input name="email" type="email" required autocomplete="email"></label>
<button class="btn" type="submit">Entrar</button>
<p class="error" id="login-error" role="alert" hidden></p>
</form>
<div id="dashboard" hidden>
<div class="row"><h2 id="who"></h2><button class="btn ghost small" id="logout" type="button">Sair</button></div>
<div class="card" id="summary"></div>
<h2>Renovar</h2>
<form id="renew" class="card form">
<label>Período <select name="periodo"><option value="anual">Anual</option><option value="mensal">Mensal</option></select></label>
<label>Número de analistas <input name="vagas" type="number" min="1" max="1000"></label>
<button class="btn" type="submit">Renovar e pagar</button>
<p class="muted" id="renew-note"></p>
<p class="error" id="renew-error" role="alert" hidden></p>
</form>
<h2>Analistas usando</h2>
<div class="card"><ul id="analysts" class="plain"></ul></div>
<h2>Pagamentos</h2>
<div class="card"><table id="orders"><thead><tr><th>Data</th><th>Tipo</th><th>Período</th><th>Valor</th><th>Situação</th></tr></thead><tbody></tbody></table></div>
<p><button class="btn ghost" id="file" type="button">Baixar arquivo da licença</button></p>
<p class="muted">O arquivo serve para ativar sem internet (<code>/licenca ativar arquivo</code>) ou para a TI colocar na pasta da equipe e cobrir todos de uma vez.</p>
</div>
</section>""", ' data-page="conta"')


page("/admin/", "Painel do fornecedor — SupAux", "Vendas, licenças, testes e vencimentos (acesso do fornecedor).",
     """<section class="wrap" id="admin">
<h1>Painel do fornecedor</h1>
<form id="admin-login" class="card form narrow">
<p>Entre com o token de administrador do servidor (<code>LICENCAS_TOKEN_ADMIN</code>). Ele fica só nesta aba do navegador.</p>
<label>Token de administrador <input name="token" type="password" required autocomplete="off"></label>
<button class="btn" type="submit">Entrar</button>
<p class="error" id="admin-error" role="alert" hidden></p>
</form>
<div id="admin-panel" hidden>
<div class="row"><p class="muted" id="admin-when"></p><button class="btn ghost small" id="admin-logout" type="button">Sair</button></div>
<div class="grid stats" id="admin-stats"></div>
<h2>Vencendo nos próximos 30 dias</h2>
<div class="card"><table id="admin-expiring"><thead><tr><th>Cliente</th><th>E-mail</th><th>Plano</th><th>Vagas</th><th>Vence</th><th>Dias</th></tr></thead><tbody></tbody></table></div>
<h2>Vendas por mês (pedidos pagos)</h2>
<div class="card"><table id="admin-sales"><thead><tr><th>Mês</th><th>Pedidos</th><th>Valor</th></tr></thead><tbody></tbody></table></div>
<h2>Versões em uso (últimos 30 dias)</h2>
<div class="card"><table id="admin-versions"><thead><tr><th>Versão</th><th>Analistas</th></tr></thead><tbody></tbody></table></div>
</div>
</section>""", ' data-page="admin"')


def legal_page(path: str, title: str, description: str, source: Path) -> None:
    page(path, title, description,
         '<section class="wrap prose legal">\n' + markdown_to_html(source.read_text(encoding="utf-8")) + "\n</section>")


legal_page("/termos/", "Termos de uso — SupAux", "Termos de uso do SupAux e deste site.", LEGAL / "termos.md")
legal_page("/privacidade/", "Política de privacidade — SupAux", "Quais dados o SupAux e este site tratam, para quê, e os seus direitos (LGPD).",
           LEGAL / "privacidade.md")


def render(path: str) -> str:
    data = PAGES[path]
    return LAYOUT.format(title=escape(data["title"]), description=escape(data["description"]),
                         nav=nav_html(path), body=data["body"], body_attrs=data["attrs"])


def target(path: str) -> Path:
    return SITE / path.strip("/") / "index.html" if path != "/" else SITE / "index.html"


def build(check: bool = False) -> list[str]:
    stale = []
    for path in PAGES:
        out, html = target(path), render(path)
        if not out.exists() or out.read_text(encoding="utf-8") != html:
            stale.append(str(out.relative_to(ROOT)))
            if not check:
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(html, encoding="utf-8")
    return stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera o site do SupAux.")
    parser.add_argument("--conferir", action="store_true", help="só confere se está em dia")
    opts = parser.parse_args(argv)
    stale = build(check=opts.conferir)
    if opts.conferir:
        print("Site em dia." if not stale else "Site desatualizado: " + ", ".join(stale))
        return 1 if stale else 0
    print(f"Site gerado em {SITE} ({len(PAGES)} páginas)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
