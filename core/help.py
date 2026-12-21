"""Ajuda dos comandos, organizada por tema (`/ajuda`, `/ajuda <tema>`, `/ajuda tudo`).

A tabela completa (`full_help`) também alimenta o autocompletar do campo.
"""
from __future__ import annotations

import unicodedata

# (chave, título, [(uso, descrição), ...]) — "|" no uso/descrição é escapado na tabela
TOPICS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("base", "📚 Base de conhecimento e busca", [
        ("/buscar <texto>", "Busca na base de conhecimento"),
        ("/procurar <termo>", "Procura em tudo: base, conversas (com um trecho da resposta), notas, consultas, modelos e roteiros"),
        ("/solucao [título]", "Salva a última resposta do chat na base de conhecimento (compartilhada com a equipe)"),
        ("/fontes", "Lista os documentos da base (clique para abrir)"),
        ("/reindexar", "Reprocessa a pasta da base de conhecimento"),
        ("/importar-url <endereço>", "Traz uma página (wiki interna, fornecedor) para a base de conhecimento"),
        ("/atualizar-web", "Baixa de novo as páginas importadas com `/importar-url`"),
        ("/glossario", "Mostra os sinônimos usados na busca (ex.: NF = nota fiscal)"),
        ("/sinonimo <termo> = <equivalente>", "Acrescenta sinônimos ao glossário"),
        ("/roteiros", "Lista os roteiros de diagnóstico da equipe"),
        ("/roteiro <nome>", "Mostra o passo a passo de um roteiro"),
    ]),
    ("banco", "🗄 Banco de dados (somente leitura)", [
        ("/sql <SELECT ...>", "Executa consulta read-only no PostgreSQL (`/sql!` repete a última)"),
        ("/tabelas [schema]", "Lista as tabelas do banco"),
        ("/tabela <nome>", "Mostra as colunas de uma tabela (erro de digitação? sugere nomes parecidos)"),
        ("/consultas", "Lista as consultas de diagnóstico salvas"),
        ("/rodar <nome> [param=valor ...]", "Executa uma consulta salva"),
        ("/explicar-sql [SELECT…|consulta]", "Explica o que a consulta faz e o plano do banco, com alertas de lentidão"),
        ("/salvar-consulta <nome> [descrição]", "Guarda o último `/sql` como consulta salva"),
        ("/exportar [xlsx|csv]", "Salva o último resultado do banco em planilha"),
        ("/comparar <perfil A> [perfil B] <SELECT…|consulta>", "Roda a mesma consulta em dois bancos e mostra só as diferenças"),
        ("/onde-esta <valor> [schema=nome]", "Descobre em que tabelas e colunas um valor aparece (ex.: código do cliente)"),
        ("/consultas-executadas [ia|equipe|nº]", "O que rodou no banco (inclusive pela IA); `equipe` mostra a auditoria de todos"),
        ("/saude-banco [perfil]", "Check-up do banco: conexões, consultas longas, bloqueios, transações esquecidas"),
        ("/banco [perfil]", "Lista os bancos configurados ou troca o banco ativo"),
        ("/armazenamento [testar|migrar|exportar]", "Situação do banco do SupAux (onde ficam conversas, lembretes, notas…), importação dos arquivos antigos e cópia dos seus dados em arquivos"),
        ("/monitorar <consulta> <intervalo> [param=valor]", "Roda uma consulta salva sozinha e avisa quando retornar linhas"),
        ("/monitores [parar nome]", "Lista ou para os monitores"),
    ]),
    ("atendimento", "🎧 Atendimento", [
        ("/log <arquivo>", "Analisa um arquivo de log (ou arraste o .log para o chat)"),
        ("/resumo", "Resume o atendimento (problema, diagnóstico, solução, próximos passos)"),
        ("/para-cliente [en|es] <texto>", "Reescreve um texto técnico em linguagem simples para o cliente (IA), opcionalmente em inglês ou espanhol"),
        ("/modelos", "Lista os modelos de resposta ao cliente"),
        ("/modelo <nome> [campo=valor ...]", "Preenche um modelo (ex.: `/modelo chamado_resolvido cliente=Maria`); `{analista}` e o `{cliente}` da conversa entram sozinhos"),
        ("/nota <cliente> | <texto>", "Registra uma nota sobre o cliente (`/nota desfazer` apaga a sua última)"),
        ("/cliente [nome]", "Notas, assuntos recorrentes (etiquetas) e conversas anteriores do cliente (sem nome: lista os clientes)"),
        ("/loja-caiu <aviso>", "Abre o atendimento da loja que caiu a partir do aviso de offline do RGConnect (colar o aviso no chat também abre); o cliente vem das notas"),
        ("/acessar [cliente]", "Abre a máquina do cliente pelo RGConnect: confere se responde e dá o link da Área de Trabalho Remota (cadastre com `/nota cliente | rgconnect: caixa01`)"),
        ("/telegram", "Perguntas pelo Telegram: mostra se o bot responde, quem pode perguntar e quantas respondeu (ligue em Configurações → Celular; por lá só a base de conhecimento responde)"),
        ("/prazo [cliente] [tempo|padrão]", "Prazo de atendimento próprio do cliente (`/prazo Padaria Silva 30 min`); o cabeçalho, o `/encerrar` e o `/relatorio` usam ele, e o SupAux avisa perto de estourar"),
        ("/horas [cliente] [10h|padrão]", "Banco de horas do cliente: horas contratadas por mês × tempo de atendimento (`/horas Padaria Silva 10h`); avisa perto do limite e entra no `/relatorio`"),
        ("/visita <cliente> <dia> <hora> [motivo]|chegar|sair|cancelar <nº>", "Visitas presenciais: agenda (`/visita Padaria Silva 22/12 14:00`, com lembrete antes), `chegar` e `sair` medem o tempo no local, que entra no `/relatorio` e no banco de horas"),
        ("/visitas", "Próximas visitas da equipe, quem está num cliente agora e o tempo no local do mês"),
        ("/implantacao [cliente] [começar|feito <nº>|desfazer <nº>|remover]", "Implantação por cliente: lista de passos da equipe (`implantacao.txt`) com o progresso de cada um; `/implantacao` mostra todos"),
        ("/versao [cliente] [versão]|referencia <versão>|desatualizados", "Versão do NCA ADM de cada cliente (`/versao Padaria Silva 4.2.15`) e quem está abaixo da versão de referência da equipe"),
        ("/certificados [dias]", "Validade do certificado digital de cada cliente (anote com `/nota cliente | certificado: vence 15/03/2027`); avisa no chat e no celular 30 e 7 dias antes"),
        ("/lembrar <quando> <texto>", "Cria um lembrete (ex.: `/lembrar 30m retornar ao cliente`); repetindo: `/lembrar toda segunda 9:00 …`, `todo dia`, `dias úteis`"),
        ("/lembretes [cancelar n]", "Lista ou cancela os lembretes pendentes"),
        ("/adiar [#nº] [quando]", "Adia o último lembrete que tocou (10 min, `30m`, `14:30`…) ou um pendente (`/adiar #3 1h`)"),
        ("/nova", "Começa um atendimento novo (a anterior fica no histórico)"),
        ("/continuar [nº|data]", "Retoma uma conversa anterior (o mesmo chamado em outro dia); aceita o nome que aparece nas dicas e nos lembretes"),
        ("/parecidos [texto]", "Seus atendimentos parecidos com este (ou com o texto), para reaproveitar a solução"),
        ("/passar <analista> [recado]", "Passa este atendimento (resumo + recado) para um colega da equipe"),
        ("/lembrar-para <analista> <quando> <texto>", "Cria um lembrete que toca no computador de um colega"),
        ("/recebidos [nº|limpar]", "O que colegas enviaram para você (atendimentos, lembretes e avisos)"),
        ("/avisar-equipe <recado>", "Manda o mesmo recado para todos os colegas (ex.: sistema fora do ar)"),
        ("/quem", "Quem da equipe está com o SupAux aberto agora (e quem está ausente)"),
        ("/ausente [motivo] [até 13:30]", "Marca você como ausente para os colegas; `/voltei` desfaz"),
        ("/voltei", "Volta a aparecer como disponível no `/quem`"),
        ("/encerrar [etiquetas]", "Encerra o atendimento (tempo, meta e etiquetas) e monta o pedido de nota para o cliente; a próxima mensagem começa outro"),
        ("/satisfacao [nota] [comentário]", "Registra a nota de 1 a 5 do cliente no último atendimento encerrado; sem nada, mostra a média e as últimas respostas"),
        ("/historico [termo] [#etiqueta]", "Lista (ou busca) as conversas anteriores, com link para abrir; `#urgente` filtra pela etiqueta"),
        ("/salvar-conversa [html|md]", "Salva esta conversa num arquivo para anexar ao chamado ou e-mail"),
    ]),
    ("fiscal", "🧾 Fiscal (NF-e e NFC-e)", [
        ("/xml <arquivo>", "Lê o XML de uma NF-e ou NFC-e (ou arraste o .xml para o chat): emitente, destinatário, valores, impostos, chave, protocolo e o que pode dar rejeição"),
        ("/chave <44 dígitos>", "Quebra a chave de acesso em UF, ano e mês, CNPJ, modelo, série, número e tipo de emissão, e confere o dígito verificador"),
        ("/cnpj <CNPJ|cliente>", "Confere o dígito e consulta a situação cadastral, o endereço e o Simples da empresa (BrasilAPI, só quando você pede; CPF só tem o dígito conferido)"),
        ("/rejeicao [código|texto]", "O que significa o código de rejeição da SEFAZ e a correção mais comum (tabela offline; a equipe completa no `rejeicoes.txt`)"),
    ]),
    ("email", "✉ E-mail e chamados", [
        ("/email <dest> | <assunto> | <texto>", "Envia um e-mail (com confirmação)"),
        ("/enviar-log <dest>", "Envia o histórico deste atendimento por e-mail"),
        ("/enviar-resumo <dest>", "Envia o resumo por e-mail, com o histórico em anexo"),
        ("/chamado [título]", "Abre um chamado com o resumo do atendimento (com confirmação)"),
        ("/gravacoes [enviar <nº> <e-mail> [| assunto]|apagar <nº>]", "Lista as gravações da tela; envia uma por e-mail (até 20 MB) ou apaga"),
    ]),
    ("relatorios", "📊 Relatórios e qualidade", [
        ("/hoje", "Painel do dia: atendimentos, lembretes, recebidos de colegas, monitores e avaliações"),
        ("/relatorio [mês|semana [anterior]] [xlsx|csv] [enviar <e-mail>]", "Relatório do mês (ou dos últimos 7 dias): atendimentos, tempo, clientes, avaliações, consultas e uso da IA; com xlsx/csv salva a planilha; com enviar manda por e-mail com a planilha anexada"),
        ("/frequentes [criar <nº>]", "Perguntas que mais se repetem (30 dias); `/frequentes criar <nº>` monta o rascunho de um documento para a base"),
        ("/painel-equipe [hoje|semana|mes|N]", "Painel do gestor: atendimentos, consultas e notas por analista e os clientes que mais voltaram"),
        ("/feedback", "Mostra as avaliações 👍/👎 e as perguntas mal respondidas"),
        ("/etiqueta [nomes|remover nome]", "Marca a conversa com etiquetas (ex.: `/etiqueta urgente nf-e`); o /relatorio conta por etiqueta"),
        ("/revisar-base [meses] [xlsx|csv]", "Documentos da base para revisar: mal avaliados, muito usados e antigos, ou sem uso há meses (padrão 6), com a sugestão do que fazer"),
        ("/relatorio automatico [agora]", "Relatório mensal automático (ligado em Configurações → E-mail / Chamados): o do mês que passou sai sozinho no dia 1, por e-mail e/ou celular; `agora` manda já"),
        ("/relatorio-base [mês] [xlsx|csv]", "Relatório da base: documentos mais usados (com 👍/👎), nunca usados, perguntas sem resposta e lacunas"),
        ("/lacunas [criar <nº> [título]|ignorar <nº>]", "Perguntas que receberam 👎 várias vezes: monta o rascunho do documento que falta na base"),
    ]),
    ("sistema", "⚙ Sistema", [
        ("/manual", "Abre o manual do usuário, com as telas e o passo a passo"),
        ("/equipe", "Mostra como este computador está ligado à pasta da equipe"),
        ("/licenca [teste|ativar <chave|arquivo>|renovar [mensal|anual]|atualizar]", "Mostra a licença (validade e vagas); pede o teste grátis de 14 dias; ativa por chave ou arquivo; gera o link de pagamento da renovação; atualiza depois de pagar"),
        ("/atualizar", "Procura versão nova no servidor, baixa e confere a assinatura; depois é só instalar pelo menu da bandeja"),
        ("/status", "Mostra o estado da IA, base e configurações"),
        ("/meus-dados", "O que o SupAux guarda sobre você, quem mais vê e por quanto tempo (LGPD)"),
        ("/diagnostico", "Testa IA, banco, e-mail, pastas e disco (quando algo não funciona)"),
        ("/sefaz [vigiar [min]|parar]", "Situação da NF-e e da NFC-e na SEFAZ (padrão GO); `vigiar` confere sozinho e avisa no chat e no celular quando cair ou voltar"),
        ("/plantao [dia|dia da semana] [analista]", "Escala de plantão da equipe (`/plantao 24/12 ana`, `/plantao sábado joao`, `/plantao eu`); fora do horário de atendimento, os avisos da equipe só vão para o celular de quem está de plantão"),
        ("/celular [testar]", "Avisos no celular (Telegram/WhatsApp) de lembretes, monitores e recados da equipe; `testar` manda uma mensagem de teste"),
        ("/online", "Tenta reconectar à OpenAI agora"),
        ("/novidades", "Mostra o que mudou nas últimas versões do SupAux"),
        ("/atalhos", "Lista os atalhos de comando (ex.: `/sl` = `/rodar sessoes_lentas`)"),
        ("/atalho <nome> = /comando ...", "Cria (ou `/atalho remover <nome>` apaga) um atalho de comando"),
        ("/ajuda [tema|tudo]", "Mostra esta ajuda"),
    ]),
]

FOOTER = ("Sem IA, qualquer texto livre é tratado como uma busca na base de conhecimento. "
          "Digite `/` para ver as sugestões de comandos (Tab completa).")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _table(commands: list[tuple[str, str]]) -> str:
    rows = ["| Comando | O que faz |", "|---|---|"]
    rows += [f"| `{usage.replace('|', chr(92) + '|')}` | {desc.replace('|', chr(92) + '|')} |"
             for usage, desc in commands]
    return "\n".join(rows)


def full_help() -> str:
    parts = ["**Comandos disponíveis** (funcionam com ou sem IA):"]
    for _, title, commands in TOPICS:
        parts += ["", f"### {title}", "", _table(commands)]
    return "\n".join(parts + ["", FOOTER])


def short_help() -> str:
    lines = ["**Comandos disponíveis** (funcionam com ou sem IA) — "
             "`/ajuda <tema>` mostra os detalhes, `/ajuda tudo` mostra todos:", ""]
    for key, title, commands in TOPICS:
        names = ", ".join(f"`{usage.split()[0]}`" for usage, _ in commands)
        lines.append(f"- **{title}** (`/ajuda {key}`): {names}")
    return "\n".join(lines + ["", FOOTER])


def topic_help(arg: str) -> str:
    wanted = _fold(arg.strip())
    if not wanted:
        return short_help()
    if wanted in ("tudo", "todos", "completa", "all"):
        return full_help()
    for key, title, commands in TOPICS:
        if wanted == key or wanted in _fold(title) or any(
                _fold(u.split()[0].lstrip("/")) == wanted.lstrip("/") for u, _ in commands):
            return f"### {title}\n\n{_table(commands)}"
    return f"Não conheço o tema `{arg.strip()}`.\n\n" + short_help()
