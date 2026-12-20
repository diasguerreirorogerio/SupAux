# SupAux — Agente de Suporte Técnico (Desktop / System Tray)

Aplicação desktop leve em PyQt6 que roda em segundo plano na bandeja do sistema
e abre um chat com um agente de IA de suporte técnico.

## Status

- [x] Interface: bandeja, menu de contexto, chat, configurações, atalho global
- [x] Agente OpenAI (LangChain `create_agent`) com memória da conversa
- [x] RAG local: busca por palavras-chave (BM25) + semântica (embeddings OpenAI)
- [x] Tool PostgreSQL estritamente read-only
- [x] Tool de e-mail com confirmação do usuário
- [x] **Modo offline**: funciona sem chave, sem crédito ou sem internet
- [x] Progresso das ferramentas no chat ("Consultando o banco…") e "Copiar mensagem"
- [x] Botões "Testar conexão" (OpenAI, PostgreSQL, SMTP) nas Configurações
- [x] Iniciar junto com o Windows (ou Linux)
- [x] Testes automatizados + CI (Ubuntu com PostgreSQL real, e Windows)
- [x] Executável Windows via PyInstaller
- [x] Respostas em streaming (o texto aparece enquanto a IA escreve)
- [x] Contagem de tokens OpenAI por sessão e por mês (`/status`)
- [x] Histórico automático das conversas + exportar conversa (.md)
- [x] Arrastar e soltar documentos no chat para adicioná-los à base
- [x] Biblioteca de consultas de diagnóstico salvas, com parâmetros (`/consultas`, `/rodar`)
- [x] LGPD: dados pessoais mascarados antes de irem para a OpenAI
- [x] Botão Parar (interrompe a resposta) e ↑/↓ para repetir mensagens anteriores
- [x] Resumo do atendimento (`/resumo`, `/enviar-resumo`), com ou sem IA
- [x] Avaliação 👍/👎 das respostas e relatório de lacunas da base (`/feedback`)
- [x] ⭐ Pesquisa de satisfação do cliente no `/encerrar` (nota de 1 a 5 com `/satisfacao`, média no `/relatorio`)
- [x] Aviso na bandeja quando a resposta fica pronta com a janela escondida
- [x] Citações clicáveis (abrem o documento original) e `/fontes`
- [x] Busca offline entende plural/singular ("licenças" encontra "licença")
- [x] Instalador `instalar.bat` + atalhos, e assistente de primeiro uso para a chave da OpenAI
- [x] Tema claro ou escuro e tamanho da fonte (Ctrl + / Ctrl − / Ctrl 0 no chat)
- [x] Base de conhecimento se atualiza sozinha ao adicionar/alterar documentos na pasta
- [x] `/historico [termo]`: lista e busca conversas anteriores
- [x] Vários bancos (perfis Produção, Homologação...) com senha própria e troca por `/banco`
- [x] Versão do app e "Sobre o SupAux" no menu da bandeja
- [x] Prints de tela: cole com Ctrl+V (ou arraste a imagem) e a IA lê o erro
- [x] Sem IA, lê o texto dos prints com o Tesseract OCR local (opcional) e busca na base
- [x] Ditado por voz no chat (🎤), pela IA ou local com o faster-whisper (opcional)
- [x] Modelos de resposta ao cliente (`/modelos`, `/modelo`), também usados pela IA
- [x] IA consulta outro perfil de banco sem trocar o ativo (comparar ambientes)
- [x] Base de conhecimento lê páginas HTML salvas, e-mails `.eml` e planilhas `.xlsx`
- [x] Pasta compartilhada da equipe para consultas salvas e modelos de resposta
- [x] Ícone da bandeja mostra o status: verde = IA online, amarelo = modo offline
- [x] `/exportar`: último resultado do banco em planilha Excel (.xlsx) ou CSV
- [x] Lembretes de acompanhamento (`/lembrar 30m retornar ao cliente`) com aviso na bandeja, também recorrentes (`/lembrar toda segunda 9:00 enviar o relatório`, `todo dia`, `dias úteis`)
- [x] "Perguntar sobre o texto copiado" no menu da bandeja e no atalho `Ctrl+Alt+Space`
- [x] Resposta que resolveu vira artigo na base (clique direito → Salvar na base)
- [x] `/salvar-consulta`: o último `/sql` vira consulta salva da equipe
- [x] Monitores: consulta salva roda sozinha e avisa na bandeja (`/monitorar bloqueios 5m`)
- [x] `/relatorio [mês]`: atendimentos, avaliações, consultas e uso da IA no mês
- [x] 📊 Relatório mensal automático: o do mês que passou sai sozinho no dia 1, por e-mail e/ou celular (`/relatorio automatico`)
- [x] Exportar/importar configurações da equipe (sem senhas)
- [x] Base de conhecimento da equipe: documentos em `<pasta da equipe>/base` entram na busca de todos
- [x] Notas por cliente (`/nota`, `/cliente`), também consultadas pela IA
- [x] Acesso remoto à máquina do cliente pelo RGConnect (`/acessar`)
- [x] "Não perturbe" no menu da bandeja (segura os avisos por 30 min, 1 h ou até amanhã)
- [x] "Reescrever para o cliente": resposta técnica vira texto simples e cordial (IA)
- [x] `/hoje`: painel do dia com atendimentos, lembretes, monitores e avaliações
- [x] Backup dos dados em .zip pelo menu da bandeja (sem o .env)
- [x] Glossário de sinônimos na busca (NF = nota fiscal), local e da equipe
- [x] `/frequentes`: perguntas que mais se repetem, candidatas a documento na base
- [x] 📌 Fixar o chat sempre por cima das outras janelas
- [x] Análise de arquivos de log (arrastar `.log`, menu da bandeja ou `/log`)
- [x] Roteiros de diagnóstico da equipe (`/roteiros`, `/roteiro`), também seguidos pela IA
- [x] Ctrl+F: localizar texto na conversa
- [x] Autocompletar de comandos e nomes no campo de mensagem (Tab)
- [x] `/procurar`: busca em tudo (base, conversas, notas, consultas, modelos, roteiros)
- [x] `/diagnostico`: testa IA, banco, e-mail, pastas e disco
- [x] 📱 Avisos no celular pelo Telegram e/ou WhatsApp (CallMeBot ou Evolution API): lembretes, monitores e recados da equipe (`/celular`)
- [x] 🚨 `/plantao`: escala de plantão da equipe; fora do horário, os avisos no celular vão só para quem está de plantão
- [x] 🔴 Loja caiu no RGConnect: colar ou encaminhar ao bot o aviso de offline abre o atendimento com o cliente das notas (`/loja-caiu`)
- [x] 💬 Perguntas pelo Telegram: o bot responde usando só a base de conhecimento, para chats autorizados (`/telegram`)
- [x] 🧾 `/xml`: lê o XML da NF-e/NFC-e (arrastar ou caminho) e aponta o que dá rejeição, sem IA e sem internet
- [x] 🧾 `/rejeicao`: códigos de rejeição da SEFAZ com a causa e a correção, offline (a equipe completa a tabela)
- [x] 🔑 `/chave`: separa as partes da chave de acesso e confere o dígito verificador (aceita CNPJ alfanumérico)
- [x] 🏢 `/cnpj`: dígito e situação cadastral da empresa (BrasilAPI, só quando pedido; CPF só o dígito)
- [x] 🧾 `/sefaz`: NF-e e NFC-e da SEFAZ (GO) no ar ou não, com vigia que avisa no celular quando cai
- [x] ⏱ `/prazo`: prazo de atendimento próprio de cada cliente, com aviso quando estiver perto de estourar
- [x] ⏳ `/horas`: banco de horas por cliente (contratado × tempo de atendimento do mês), com aviso perto do limite
- [x] 🚗 `/visita`: visitas presenciais com lembrete antes e tempo no local, que entra no `/relatorio` e no banco de horas
- [x] 🧩 `/implantacao`: lista de passos de implantação com o progresso de cada cliente (a equipe define os passos)
- [x] 🏷 `/versao`: versão do NCA ADM de cada cliente e quem está abaixo da versão de referência
- [x] 📜 `/certificados`: validade do certificado digital de cada cliente, com aviso 30 e 7 dias antes
- [x] `/continuar`: retoma uma conversa anterior com o contexto para a IA
- [x] 📷 Capturar uma área da tela e anexar ao chat
- [x] ⏺ Gravar a tela em vídeo (MP4) para mostrar um erro ou um passo a passo
- [x] Retenção do histórico (LGPD): apaga conversas com mais de N dias
- [x] `/importar-url`: páginas da wiki interna ou de fornecedores entram na base
- [x] Clique direito numa resposta: Copiar código e Enviar por e-mail
- [x] `/ajuda` por temas (`/ajuda banco`, `/ajuda tudo`) e F1
- [x] Novidades da versão mostradas uma vez após atualizar (`/novidades`, `CHANGELOG.md`)
- [x] 🙈 Ocultar dados pessoais na tela (compartilhamento de tela com o cliente)
- [x] Ações rápidas abaixo das respostas e botão "↓ Novas mensagens"
- [x] IA local ou da empresa: servidor compatível com a OpenAI (Ollama, LM Studio, Azure, gateway)
- [x] "Relatar problema do SupAux…": pacote com log, testes e configurações, sem dados sensíveis
- [x] Cliente com notas citado na pergunta vira atalho "📝 Notas" na resposta
- [x] Atalhos de comando personalizados (`/atalho`, `/atalhos`) e "Você quis dizer…?"
- [x] `/chamado`: abre chamado no sistema da empresa (webhook) com confirmação, ou gera o texto
- [x] Exemplos de chamado (Jira, integradores), `TICKET_AUTH` e a IA abrindo chamado a pedido
- [x] `/para-cliente` em inglês ou espanhol
- [x] Tema automático (segue o Windows), ↑/↓ lembrado entre execuções e "Copiar tabela" para o Excel
- [x] `/salvar-conversa`: conversa em HTML ou Markdown para anexar ao chamado (Ctrl+S); duração no `/resumo`
- [x] `/explicar-sql`: o que a consulta faz e por que pode estar lenta (EXPLAIN sem executar), botão 🔍 Explicar
- [x] Sugestão de índice para o DBA e a IA analisando consultas lentas (ferramenta `explicar_consulta`)
- [x] `/comparar`: a mesma consulta em dois bancos (ex.: Produção × Homologação), só as diferenças
- [x] `/saude-banco`: check-up do PostgreSQL (bloqueios, consultas longas, conexões), também pela IA
- [x] `/onde-esta`: em que tabelas e colunas um valor aparece
- [x] `/consultas-executadas`: registro do que rodou no banco (inclusive pela IA)
- [x] Manual do usuário com telas (`docs/manual/index.html`, `/manual`, menu da bandeja)
- [x] Controle de licença offline (arquivo assinado Ed25519, `/licenca`, teste de 14 dias, vagas por analista)
- [x] Kit de implantação do servidor (Docker + HTTPS), `scripts/verificar_venda.py` e guia `docs/COLOCAR_A_VENDA.md`
- [x] Modelo de Termos de uso e Política de privacidade (`docs/legal/`), publicado no site e exigido pelo verificador de vendas
- [x] Site e painel do cliente (`site/`, `scripts/gerar_site.py`): planos, contratação, renovação e pagamento, arquivo da licença
- [x] Pagamento da licença pelo Mercado Pago (`/licenca renovar`, webhook assinado, renovação e estorno)
- [x] Servidor de licenças (`servidor_licencas/`): ativação por chave `SUPX-…`, renovação automática, vagas por analista e administração; o pagamento é a fase seguinte
- [x] Executável pelo GitHub (`.github/workflows/build-exe.yml`): monta o `SupAux.exe` num Windows, testa por dentro (`--selftest`) e publica o `.zip`
- [x] Uso em equipe: notas de clientes compartilhadas, auditoria central de consultas e aviso de versão nova
- [x] Instalação padronizada (`instalar.bat /equipe`), configuração padrão da equipe, `/equipe` e guia de implantação
- [x] `/painel-equipe`: painel do gestor (consultas e notas por analista, exportável para Excel)
- [x] `/passar`, `/lembrar-para` e `/recebidos`: passar atendimento e lembrar colegas pela pasta da equipe
- [x] Retenção (LGPD) da auditoria e da caixa da equipe, configurável (Configurações → Geral)

## IA local ou da empresa (Ollama, LM Studio, Azure…)

Além da OpenAI, o SupAux fala com qualquer servidor **compatível com a OpenAI**:
em Configurações → IA / RAG, escolha *Servidor compatível* e informe o endereço,
por exemplo `http://localhost:11434/v1` (Ollama) ou `http://localhost:1234/v1`
(LM Studio). **Listar modelos…** mostra os modelos do servidor para escolher; o
modelo de embeddings também precisa existir lá (no Ollama, por exemplo,
`ollama pull nomic-embed-text`). A chave é opcional: se o servidor pedir uma
(gateway, Azure), coloque-a em `OPENAI_API_KEY` no `.env`. Assim os dados do
atendimento não saem da rede da empresa e não há custo por token; o
mascaramento de dados pessoais continua valendo (pode ser desligado se o
servidor for interno). O restante funciona igual, inclusive o modo offline se o
servidor cair.

## Online × offline

| Situação | Comportamento |
|---|---|
| Chave OpenAI válida e com crédito | IA responde usando as tools; busca híbrida na base |
| Sem `OPENAI_API_KEY` | Modo offline desde o início |
| Sem crédito / chave inválida | Cai para offline na hora e não tenta a IA por 30 min (`/online` força) |
| Sem internet / instabilidade | Cai para offline e tenta a IA de novo após 1 min |

No modo offline, texto livre vira busca na base de conhecimento **e nas suas
conversas anteriores** (um atendimento parecido aparece com um trecho da resposta
e o `/continuar` pronto), e os comandos abaixo funcionam sempre (com ou sem IA).
O cabeçalho do chat mostra o modo atual.

| Comando | O que faz |
|---|---|
| `/buscar <texto>` | Busca na base de conhecimento |
| `/sql <SELECT ...>` | Consulta read-only no PostgreSQL |
| `/tabelas [schema]` / `/tabela <nome>` | Explora o schema |
| `/modelos` / `/modelo <nome> campo=valor` | Lista ou preenche modelos de resposta ao cliente |
| `/banco [perfil]` | Lista os bancos configurados ou troca o ativo (ex.: `/banco homologacao`) |
| `/armazenamento [testar\|migrar\|exportar]` | Situação do banco do próprio SupAux (conversas, lembretes, notas…), importação dos arquivos antigos de `data\` e cópia dos seus dados em arquivos |
| `/comparar <perfil A> [perfil B] <SELECT… \| consulta>` | Roda a mesma consulta em dois bancos e mostra só as diferenças |
| `/onde-esta <valor> [schema=nome]` | Descobre em que tabelas e colunas um valor aparece (código de cliente, pedido, e-mail…) |
| `/consultas-executadas [ia\|equipe\|nº]` | O que rodou no banco (inclusive pela IA), com banco, linhas, tempo e erro |
| `/manual` | Abre o manual do usuário (com as telas) no navegador |
| `/passar <analista> [recado]` | Passa o atendimento (resumo + recado) para um colega |
| `/lembrar-para <analista> <quando> <texto>` | Lembrete que toca no computador de um colega |
| `/recebidos [nº\|limpar]` | O que colegas enviaram para você |
| `/avisar-equipe <recado>` | O mesmo recado para todos os colegas (ex.: sistema fora do ar) |
| `/quem` · `/ausente [motivo] [até 13:30]` · `/voltei` | Quem está com o SupAux aberto agora; marcar e desmarcar a sua ausência |
| `/encerrar [etiquetas]` | Encerra o atendimento (tempo, meta e etiquetas) e monta o pedido de nota para o cliente; a próxima mensagem começa outro |
| `/satisfacao [nota] [comentário]` | Registra a nota de 1 a 5 do cliente no último atendimento encerrado; sem nada, mostra a média e as últimas respostas |
| `/painel-equipe [hoje\|semana\|mes\|N]` | Painel do gestor: consultas ao banco e notas por analista, na pasta da equipe |
| `/equipe` | Mostra como este computador está ligado à pasta da equipe |
| `/saude-banco [perfil]` | Check-up do banco: conexões, consultas longas, sessões bloqueadas, transações esquecidas, cache |
| `/consultas` | Lista as consultas de diagnóstico salvas |
| `/rodar <nome> [param=valor ...]` | Executa uma consulta salva (ex.: `/rodar sessoes_lentas minutos=5`) |
| `/email <dest> \| <assunto> \| <texto>` | Envia e-mail (com confirmação) |
| `/enviar-log <dest>` | Envia o histórico do atendimento como anexo |
| `/reindexar` | Reprocessa a base (também no menu da bandeja) |
| `/resumo` / `/enviar-resumo <dest>` | Resume o atendimento (problema, diagnóstico, solução, próximos passos, duração) e envia por e-mail |
| `/salvar-conversa [html\|md]` | Salva esta conversa em `data/exportacoes/` (HTML para o navegador ou Markdown) para anexar ao chamado |
| `/fontes` | Lista os documentos da base, com links para abrir |
| `/nota <cliente> \| <texto>` | Registra uma nota sobre o cliente (`/nota desfazer` apaga a sua última) |
| `/cliente [nome]` | Notas, assuntos recorrentes (etiquetas) e conversas anteriores do cliente (sem nome: lista os clientes) |
| `/acessar [cliente]` | Abre a máquina do cliente pelo RGConnect: confere se responde e dá o link da Área de Trabalho Remota (cadastre com `/nota cliente \| rgconnect: caixa01`) |
| `/monitorar <consulta> <intervalo> [param=valor]` | Roda uma consulta salva sozinha e avisa quando retornar linhas |
| `/monitores [parar nome]` | Lista ou para os monitores |
| `/etiqueta urgente nf-e` | Marca a conversa com etiquetas (`/etiqueta remover urgente` tira); o `/relatorio` conta por etiqueta |
| `/relatorio [mês]` | Relatório do mês (`/relatorio anterior`, `/relatorio 09/2026`), com um bloco **Destaques** em frases curtas quando algo muda ou chama atenção |
| `/revisar-base [meses] [xlsx\|csv]` | Documentos da base para revisar: mal avaliados, muito usados e antigos, ou sem uso há meses (padrão 6), com a sugestão do que fazer |
| `/relatorio automatico [agora]` | Relatório mensal automático, ligado em Configurações → E-mail / Chamados: no dia 1 o do mês que passou sai sozinho, por e-mail (com a planilha) e/ou um resumo no celular, sem pedir confirmação; `agora` manda já o do mês passado |
| `/relatorio-base [mês] [xlsx\|csv]` | Uso da base no mês: documentos mais e nunca usados, 👍/👎, perguntas sem resposta |
| `/salvar-consulta <nome> [descrição]` | Guarda o último `/sql` como consulta salva |
| `/explicar-sql [SELECT… \| consulta param=valor]` | Explica a consulta (tabelas, filtros, junções) e o plano do banco (EXPLAIN, sem executar), com alertas de lentidão |
| `/exportar [csv]` | Salva o último resultado do banco em planilha (.xlsx ou .csv) |
| `/lembrar <quando> <texto>` | Cria um lembrete (`30m`, `2h`, `1h30`, `14:30`; repetindo: `toda segunda 9:00`, `todo dia 8:30`, `dias úteis 18:00`) |
| `/lembretes [cancelar n]` | Lista ou cancela os lembretes pendentes |
| `/adiar [#nº] [quando]` | Soneca: adia o lembrete que acabou de tocar (10 min, `30m`, `14:30`) ou um pendente (`/adiar #3 1h`) |
| `/log <arquivo>` | Analisa um arquivo de log (ou arraste o .log para o chat) |
| `/roteiros` | Lista os roteiros de diagnóstico da equipe |
| `/roteiro <nome>` | Mostra o passo a passo de um roteiro |
| `/para-cliente <texto>` | Reescreve um texto técnico em linguagem simples para o cliente (IA) |
| `/frequentes [criar <nº>]` | Perguntas que mais se repetem nos últimos 30 dias; `criar <nº>` monta o rascunho de um documento para a base |
| `/glossario` | Sinônimos usados na busca (ex.: NF = nota fiscal) |
| `/sinonimo <termo> = <equivalente>` | Acrescenta sinônimos ao glossário |
| `/hoje` | Painel do dia: atendimentos, lembretes, recebidos de colegas, monitores e avaliações |
| `/continuar [nº\|data]` | Retoma uma conversa anterior (o mesmo chamado em outro dia) |
| `/parecidos [texto]` | Seus atendimentos parecidos com o atual, para reaproveitar a solução |
| `/historico [termo] [período]` | Lista as conversas anteriores ou busca um termo nelas (sem diferenciar acentos). Período no fim: `hoje`, `ontem`, `semana`, `mês` ou `desde 01/10`, como em `/historico padaria sol semana`; `#urgente` filtra pela etiqueta |
| `/feedback` | Saldo das avaliações 👍/👎 e perguntas mal respondidas |
| `/importar-url <endereço>` | Traz uma página (wiki interna, fornecedor) para a base de conhecimento |
| `/atualizar-web` | Baixa de novo as páginas importadas com `/importar-url` |
| `/procurar <termo>` | Procura em tudo: base, conversas (com um trecho da resposta), notas, consultas, modelos e roteiros |
| `/solucao [título]` | Salva a última resposta do chat na base de conhecimento (compartilhada com a equipe) |
| `/nova` | Começa um atendimento novo (a anterior fica no histórico) |
| `/diagnostico` | Testa IA, banco, e-mail, pastas e disco (quando algo não funciona) |
| `/prazo [cliente] [tempo\|padrão]` | Prazo de atendimento próprio do cliente (`/prazo Padaria Silva 30 min`, `1h30`, `2h`); o cabeçalho, o `/encerrar` e o `/relatorio` usam ele no lugar da meta geral, e o SupAux avisa no chat e no celular perto de estourar e quando estoura |
| `/horas [cliente] [10h\|padrão]` | Banco de horas por cliente: `/horas Padaria Silva 10h` anota as horas contratadas por mês; `/horas` mostra contratado × usado de todos (`/horas anterior`, mês passado). Soma o tempo dos atendimentos que citam o cliente (da equipe toda com o banco do SupAux); avisa no chat e no celular aos 80% e quando estoura; aparece no `/cliente` e no `/relatorio` |
| `/visita <cliente> <dia> <hora> [motivo]` | Agenda uma visita presencial (`/visita Padaria Silva 22/12 14:00 trocar o servidor`; também `hoje`, `amanhã`) com lembrete 1 h antes; `/visita chegar [cliente]` e `/visita sair [o que foi feito]` medem o tempo no local, anotado nas notas do cliente e somado no `/relatorio` e no banco de horas; `/visita cancelar <nº>` |
| `/visitas` | Próximas visitas da equipe, quem está num cliente agora e o tempo no local do mês |
| `/implantacao [cliente] [começar\|feito <nº>\|desfazer <nº>\|remover]` | Implantação por cliente: `/implantacao Padaria Silva começar` abre a lista de passos, `feito 3 4` marca (com quem e quando), sem ação mostra os passos; `/implantacao` lista todos com o progresso e o próximo passo; `/implantacao modelo` mostra os passos (a equipe troca no `implantacao.txt` da pasta da equipe) |
| `/versao [cliente] [versão]` | Versão do NCA ADM de cada cliente: `/versao Padaria Silva 4.2.15` anota (nota comum), `/versao referencia 4.3.0` define a versão da equipe, `/versao` lista do mais atrasado ao mais novo e `/versao desatualizados` só os abaixo da referência. O nome do sistema fica em Configurações → Geral |
| `/certificados [dias]` | Validade do certificado digital de cada cliente, anotada em nota (`/nota cliente \| certificado: vence 15/03/2027`); aviso no chat e no celular 30 e 7 dias antes e no dia |
| `/xml <arquivo>` | Lê o XML de uma NF-e ou NFC-e (ou arraste o .xml para o chat): emitente, destinatário, valores, impostos, pagamento, chave (com o dígito conferido) e protocolo; aponta soma dos itens, pagamento, CNPJ/CPF/GTIN, NCM, CFOP e chave que dariam rejeição. Só lê, nada sai do computador |
| `/chave <44 dígitos>` | Separa a chave de acesso (NF-e, NFC-e, CT-e, MDF-e) em UF, ano e mês, CNPJ, modelo, série, número, tipo de emissão e código, e confere o dígito verificador (mostra o certo quando está errado); aceita CNPJ alfanumérico |
| `/cnpj <CNPJ\|cliente>` | Confere o dígito e consulta os dados públicos da empresa: situação cadastral, abertura, atividade, porte, Simples/MEI e endereço (sem sócios). Vai para a BrasilAPI só quando você usa o comando, levando só o CNPJ; guarda por 7 dias. Com o nome do cliente, usa o CNPJ das notas dele. CPF: só o dígito |
| `/rejeicao [código\|texto]` | O que significa o código de retorno da SEFAZ (NF-e/NFC-e) e a correção mais comum, numa tabela offline; `/rejeicao duplicidade` procura pelo texto. A equipe acrescenta ou corrige códigos no `rejeicoes.txt` da pasta da equipe (`539 \| texto \| correção`) |
| `/sefaz [vigiar [min]\|parar]` | Situação da NF-e (Portal Nacional) e da NFC-e (servidor da SEFAZ) da UF configurada; `vigiar` avisa no chat e no celular quando cair ou voltar |
| `/loja-caiu <aviso>` | Abre o atendimento da loja a partir do aviso de máquina ou rede offline do RGConnect (colar o aviso no chat faz o mesmo), com o cliente das notas (`rede rgconnect: <rede>`, as máquinas do `/acessar` ou o nome na rede). Com a opção em Configurações → Celular, encaminhar o aviso ao bot do Telegram abre um atendimento novo no histórico, só dos chats autorizados |
| `/telegram` | Perguntas pelo Telegram (Configurações → Celular): o bot responde usando só a base de conhecimento, só para os chats autorizados; nenhum comando roda por lá. Mostra se está ligado, quem pode perguntar e quantas respondeu |
| `/plantao [dia\|dia da semana] [analista]` | Escala de plantão da equipe: `/plantao 24/12 ana`, `/plantao 24/12 a 31/12 joao`, `/plantao sábado maria` (toda semana), `/plantao eu`, `/plantao remover 24/12`; sem nada, mostra os próximos 7 dias. Fora do horário de atendimento (Configurações → Celular, padrão seg-sex 08:00-18:00), os avisos de monitores e da equipe só vão para o celular de quem está de plantão; lembretes vão sempre |
| `/celular [testar]` | Avisos no celular (Telegram e/ou WhatsApp) de lembretes, monitores e recados da equipe; `testar` manda uma mensagem de teste |
| `/atalhos` / `/atalho <nome> = /comando` | Lista ou cria atalhos (ex.: `/sl` = `/rodar sessoes_lentas minutos=5`) |
| `/chamado [título]` | Abre um chamado com o resumo do atendimento (com confirmação) |
| `/novidades [tudo]` | O que mudou nas últimas versões (também aparece sozinho após atualizar) |
| `/status`, `/online`, `/ajuda` | Estado (inclui tokens gastos), reconectar à IA, ajuda |
| `/meus-dados` | O que o SupAux guarda sobre você, quem mais vê e por quanto tempo (LGPD) |

## Base de conhecimento

Coloque os arquivos em `data/knowledge_base/` (subpastas são aceitas):
`.md .txt .sql .pdf .docx .log .csv .json .xml .yaml .html .eml .xlsx ...`.
Páginas HTML (ex.: wiki salva com *Salvar como*) entram sem menus e scripts;
e-mails `.eml` (arraste do Outlook/Thunderbird para a pasta) entram com
remetente, data e assunto; planilhas `.xlsx` entram aba por aba, cada linha como
`Coluna: valor`, e a citação indica a aba.
A indexação roda em segundo plano ao iniciar e, com o app aberto, se atualiza
sozinha em até 15 s quando você adiciona, altera ou remove documentos na pasta
(opção em Configurações → Geral). Ela é incremental: só arquivos novos
ou alterados são reprocessados, e os embeddings ficam em cache (`data/index/`),
então não há custo repetido. Sem crédito, a base continua funcionando por
palavras-chave. Os arquivos em `exemplos/` servem só para teste.

### Páginas da web na base

`/importar-url https://wiki.empresa/suporte/erro-1045` baixa a página, salva em
`data/knowledge_base/web/` (com o endereço de origem anotado) e reindexa: ela
passa a aparecer nas buscas como qualquer documento. `/importar-url` sem
endereço lista as páginas já importadas e `/atualizar-web` baixa todas de novo
quando mudarem. Usa o proxy configurado no Windows/ambiente. Páginas que exigem
login não podem ser baixadas assim: salve pelo navegador (*Salvar como…*) e
arraste o `.html` para o chat.

## Vários bancos (perfis)

Em **Configurações → Banco de dados**, crie perfis com **Novo…**, por exemplo
Produção, Homologação ou um cliente específico. O perfil selecionado ao salvar
fica ativo, e no chat `/banco` lista os perfis e `/banco <nome>` troca o ativo
(sem diferenciar acentos). Cada perfil pode ter a própria senha no `.env`:

```
PG_PASSWORD_PRODUCAO=...
PG_PASSWORD_HOMOLOGACAO=...
PG_PASSWORD=...        # usada pelos perfis sem senha própria
```

## Banco de dados do próprio SupAux

Os dados do SupAux (conversas, lembretes, notas de clientes, avaliações, etiquetas, uso da base e da IA,
lacunas, monitores, atalhos e consultas executadas) podem ficar em um **PostgreSQL central** em vez de arquivos
na pasta `data\`. Preencha **Configurações → Banco do SupAux** (host, porta, banco, usuário, schema), ponha a
senha em `SUPAUX_APP_DB_PASSWORD` no `.env` e reabra. O SupAux cria as tabelas sozinho e importa os arquivos
antigos (que ficam guardados em `importados\`). É um banco separado do banco do cliente: a IA e o `/sql` nunca
chegam nele. Se o banco cair, o SupAux avisa, segue gravando em arquivo e volta para o banco sozinho quando ele responder (o cabeçalho do chat mostra 🗄 banco ou ⚠ banco fora). `/armazenamento` mostra a situação,
`/armazenamento testar` confere a conexão e `/armazenamento migrar` importa de novo. Passo a passo para o
administrador, tabelas e segurança: [`docs/BANCO_DE_DADOS.md`](docs/BANCO_DE_DADOS.md). Documentos da base de
conhecimento, modelos, roteiros, consultas `.sql` e gravações continuam em arquivos.

## Atualizar (instalação pelo código-fonte)

Dê duplo clique em **`atualizar.bat`**, na pasta do SupAux. Ele:
1. pede ao SupAux aberto que feche;
2. baixa a versão nova do GitHub (ou use `atualizar.bat --zip arquivo.zip` com um ZIP
   já baixado);
3. guarda a versão atual em `data\atualizacoes\fonte-anterior-*`;
4. troca os arquivos do programa e atualiza as dependências.

O SupAux avisa ao abrir quando há versão nova no GitHub (uma consulta por dia;
desliga em Configurações → Geral).

Configurações, `.env`, `.venv` e tudo em `data\` ficam como estão: dos exemplos de
`data\`, só entram os que ainda não existem. Se for a mesma versão, não faz nada
(`--forcar` reinstala). Pastas clonadas com git usam `git pull` e depois `instalar.bat`.

## Prints de tela e modelos de resposta

- **📷 Capturar área da tela** (botão ao lado do campo ou menu da bandeja): o chat
  sai da frente, você arrasta um retângulo sobre o erro e o recorte vira anexo da
  próxima mensagem. Esc cancela.
- **⏺ Gravar a tela** (botão ao lado do 📷 ou menu da bandeja): o chat sai da
  frente e a tela onde está o mouse é gravada em vídeo MP4, sem som, a 10 quadros
  por segundo (uns 5 MB por minuto). O botão vira **⏹ m:ss**; clique nele, ou em
  **Parar gravação da tela** no menu da bandeja, para terminar. A gravação para
  sozinha em 10 minutos de gravação. Para digitar uma senha ou abrir uma tela com
  dados de cliente, use **⏸** (ou **Pausar gravação** no menu da bandeja) e depois
  **▶ / Continuar gravação**: o trecho pausado fica fora do vídeo, que continua no
  mesmo arquivo. O vídeo fica em `data/gravacoes/` (menu **Abrir pasta →
  Gravações da tela**) e o chat mostra o link do arquivo, a duração e o tamanho.
  Nada é enviado para fora do computador; o vídeo mostra tudo o que estava na tela,
  então confira se não aparecem dados de clientes antes de mandar a alguém. As
  gravações seguem a mesma retenção do histórico (Configurações → Geral). Usa o
  módulo de multimídia do próprio Qt: não precisa instalar nada.
- **Gravar só uma janela** (botão direito no ⏺, ou no menu da bandeja): escolha a
  janela (o sistema do cliente, por exemplo) e só ela vai para o vídeo; e-mail,
  outras conversas e o resto da área de trabalho ficam de fora. Se a janela for
  fechada, a gravação para e o que foi gravado até ali é salvo. Disponível no
  Windows; onde o sistema não oferece, o SupAux avisa e você grava a tela inteira.
- **Atalho para pausar:** enquanto grava, **Ctrl+Alt+P** pausa e continua sem abrir
  menus (muda em Configurações → Geral; o atalho só existe durante a gravação).
- **Atualização automática** (build comercial com servidor de licenças): o SupAux
  avisa ao abrir quando há versão nova. `/atualizar` baixa e confere a assinatura e o
  SHA-256; depois, **Instalar atualização e reiniciar** no menu da bandeja troca os
  arquivos e reabre o programa. Configurações, histórico, licença e `.env` ficam como
  estão, e a versão anterior é guardada. Para publicar, veja
  `servidor_licencas/README.md`.
- **`/gravacoes`** lista as gravações (a nº 1 é a mais recente) com duração e
  tamanho. `/gravacoes enviar 1 cliente@empresa.com | Assunto` manda o vídeo por
  e-mail como anexo, com a mesma confirmação dos outros e-mails (até 20 MB; acima
  disso, grave um trecho menor usando a pausa). `/gravacoes apagar 1` apaga.
- **Print do cliente:** copie a imagem e cole no chat com **Ctrl+V**, ou arraste o
  arquivo `.png`/`.jpg` para a janela. Ela fica anexada à próxima mensagem, e dá
  para enviar só a imagem. A IA lê o erro e busca a explicação na base. São no
  máximo 3 imagens por mensagem, reduzidas para economizar tokens. Sem IA, o
  SupAux lê o texto do print com o **Tesseract OCR**, se ele estiver instalado
  no computador (opcional e gratuito; tudo local, nada sai da máquina), mostra o
  que leu e busca na base e nas conversas anteriores. Sem o Tesseract, avisa que
  não consegue ler imagens. O caminho do Tesseract pode ser informado em
  Configurações → Geral (vazio = procura sozinho), e o `/diagnostico` mostra se
  ele foi encontrado. **Atenção:** o mascaramento de dados pessoais vale só para texto.
- **Ditado por voz:** o botão 🎤 ao lado da caixa de mensagem grava a sua voz (até 2
  minutos; clique de novo para parar) e escreve o texto na caixa, para você conferir e
  enviar. A transcrição usa a IA configurada (Whisper da OpenAI ou o servidor
  compatível; o áudio é enviado e apagado em seguida). Para ditar sem internet, instale
  o pacote opcional `faster-whisper` e informe o modelo (ex.: `small`) em Configurações →
  Geral: aí o áudio não sai do computador. Sem IA e sem o modelo local, o botão explica
  por que não dá para ditar. Fechar o chat no meio da gravação descarta o áudio.
- **Modelos de resposta:** cada `.md` em `data/modelos/` é um texto pronto. A
  primeira linha `# Título` é a descrição, e campos como `{cliente}` são
  preenchidos no uso. `{data}` e `{hora}` são automáticos:

  ```
  /modelo chamado_resolvido cliente="Maria Silva" protocolo=12345
  ```

  Os campos não informados continuam como `{campo}` para você completar.
  Depois, clique com o botão direito na resposta → *Copiar mensagem*. A IA
  também usa os modelos quando você pede algo como "redija a resposta ao cliente".

## Consultas de diagnóstico salvas

Cada arquivo `.sql` em `data/consultas/` é uma consulta que a equipe revisou. A
primeira linha de comentário vira a descrição, e os parâmetros são escritos
como `:nome`:

```sql
-- Sessões abertas de um usuário do banco (ex.: usuario=erp_app)
SELECT pid, client_addr, state FROM pg_stat_activity WHERE usename = :usuario
```

Rode com `/rodar sessoes_do_usuario usuario=erp_app`. A IA também lista e usa
essas consultas, e as prefere a escrever SQL do zero. Os valores são enviados ao
banco como parâmetros, nunca colados no texto do SQL, então não há SQL injection.
Todas passam pela mesma validação read-only. Já vêm prontas: `sessoes_lentas`,
`bloqueios`, `conexoes_por_usuario`, `sessoes_do_usuario` e `maiores_tabelas`.

### Pasta compartilhada da equipe

Em Configurações → IA / RAG → **Pasta compartilhada da equipe**, aponte para uma
pasta de rede (ex.: `\\servidor\suporte\supaux`). As consultas de
`<pasta>/consultas` e os modelos de `<pasta>/modelos` passam a aparecer para
todos, marcados com 👥 em `/consultas` e `/modelos`. Se um arquivo local tiver o
mesmo nome, vale o local; se a pasta de rede estiver fora do ar, o SupAux segue
só com os arquivos locais. A pasta abre pelo menu da bandeja → *Abrir pasta* →
*Pasta da equipe*.

Documentos em `<pasta>/base` (manuais, procedimentos, soluções da equipe, em
qualquer formato aceito) entram na base de conhecimento de todos, citados com 👥
(ex.: `👥 procedimentos/certificado.md`) e com link para abrir. Mudanças nessa
pasta também são reindexadas sozinhas. Se a rede cair, a busca continua com a
última cópia indexada. Para compartilhar uma solução salva com o botão direito,
mova o arquivo de `data/knowledge_base/solucoes/` para `<pasta>/base/`.

### Exportar para planilha

Depois de qualquer consulta (`/sql`, `/rodar`, `/tabelas` ou uma consulta feita
pela IA), `/exportar` salva o resultado em Excel e `/exportar csv` em CSV (separado
por `;`, abre direto no Excel em português). Os arquivos ficam em
`data/exportacoes/` e a resposta traz um link para abrir. A planilha tem os
valores completos (sem mascarar), porque não sai do computador.

### Transformar um `/sql` em consulta salva

Acertou uma consulta com `/sql` (ou a IA montou uma que funcionou)? Use
`/salvar-consulta pedidos_travados Pedidos parados há mais de 1 dia` e ela vira
`data/consultas/pedidos_travados.sql`, pronta para `/rodar pedidos_travados`.
Para pedir valores na hora, edite o arquivo e troque o valor fixo por
`:parametro`. Para compartilhar com a equipe, copie o arquivo para a pasta da
equipe.

## Aprender com os atendimentos

Quando uma resposta resolver o problema, clique com o botão direito nela →
**Salvar na base de conhecimento…**, confirme o título e pronto: ela vira um
artigo em `data/knowledge_base/solucoes/` (com o problema e a solução) e já entra
nas próximas buscas, com ou sem IA. Com o tempo, a base passa a ter as soluções
reais da equipe, não só os manuais.

**Base viva (`/lacunas`).** O 👎 numa resposta é o sinal de que falta conhecimento. Quando perguntas
parecidas recebem 👎 três vezes ou mais (em ocasiões diferentes, sem uma boa resposta depois), o SupAux
avisa ao abrir e `/lacunas` lista os casos. `/lacunas criar <nº>` monta um rascunho com o problema, as
variações da pergunta e as respostas que falharam; você escreve a solução, move o arquivo para a base e usa
`/reindexar`. `/lacunas ignorar <nº>` encerra um caso. A semelhança vem das palavras da pergunta (sem IA) e usa o
glossário de sinônimos (`/glossario`), então “NF” e “nota fiscal” contam como a mesma coisa.

## Retomar um atendimento

O cliente voltou no dia seguinte? `/continuar` lista as últimas conversas e
`/continuar 2` retoma a escolhida: o chat mostra a primeira pergunta e a última
resposta, as novas mensagens continuam no mesmo arquivo de histórico e, com a IA
online, a próxima pergunta já vai com o que foi feito antes (com os dados
pessoais mascarados).

O histórico pode ser apagado automaticamente: em Configurações → Geral,
**Apagar conversas com mais de N dias** (0 = nunca). A limpeza roda ao abrir o
SupAux e só remove os arquivos de conversa do próprio SupAux.

## Procurar em tudo e diagnóstico

`/procurar certificado` procura o termo de uma vez na base de conhecimento, nas
conversas anteriores, nas notas de clientes e nas consultas, modelos e roteiros
(sem diferenciar acentos), com links para abrir.

`/diagnostico` é para quando o próprio SupAux não funciona como esperado: testa
de verdade a chave da OpenAI (gasta poucos tokens), a conexão com o banco ativo, o
login no SMTP (sem enviar e-mail), a base de conhecimento, a pasta da equipe, a
permissão de escrita em `data/` e o espaço em disco, e mostra uma tabela com
✅/⚠/❌ e o motivo de cada item.

## Analisar um arquivo de log

Arraste o arquivo `.log` para a janela do chat, use o menu da bandeja →
**Analisar arquivo de log…** ou digite `/log C:\caminho\app.log`. O SupAux lê só
o final do arquivo (até 256 KB, então logs enormes não são problema), separa as
linhas de erro, agrupa as repetidas (ignorando datas, horas e números que variam,
mas mantendo códigos como `ORA-12541` ou `erro 1045`) e mostra uma tabela com
quantas vezes cada erro apareceu. Com a IA online, esse resumo (e não o arquivo
inteiro, sempre com os dados pessoais mascarados) vai para diagnóstico, que
consulta a base de conhecimento. Sem IA, os códigos de erro são procurados na
base.

## Roteiros de diagnóstico

Cada `.md` em `data/roteiros/` é um passo a passo da equipe (primeira linha
`# Título`, depois os passos), por exemplo `lentidao_sistema` e
`usuario_nao_entra`, que já vêm prontos e usam as consultas salvas. `/roteiros`
lista, `/roteiro lentidao_sistema` mostra. A IA também consulta os roteiros e
segue o passo a passo quando o problema combina. Roteiros em
`<pasta da equipe>/roteiros` aparecem para todos (👥).

## Abrir chamado (`/chamado`)

Ao fim do atendimento, `/chamado` (ou `/chamado NF rejeitada na Padaria`) monta o
chamado: título (a primeira pergunta, se você não informar), cliente (quando a
conversa cita um cliente que tem notas) e descrição (o resumo do atendimento).

- **Sem sistema configurado:** o texto vem pronto para copiar e colar.
- **Com sistema configurado** (Configurações → E-mail / Chamados → *Sistema de
  chamados*): o SupAux mostra o chamado numa janela de confirmação e só envia se
  você clicar em *Abrir chamado*. O envio é um POST JSON
  `{"titulo", "descricao", "cliente", "origem": "SupAux"}`; se o sistema pedir
  token, coloque-o em `TICKET_TOKEN` no `.env`. Para outro formato (Jira, GLPI…),
  crie `data/chamado_modelo.json` com os marcadores `{titulo}`, `{descricao}`,
  `{cliente}` e `{analista}`, por exemplo
  `{"fields": {"summary": "{titulo}", "description": "{descricao}"}}`. Funciona com
  qualquer ferramenta que receba webhooks (GLPI, Jira, Zendesk, Power Automate,
  n8n). O número do chamado devolvido pelo sistema aparece no chat.
- **Exemplos prontos** em `data/exemplos_chamado/` (Jira e integradores), com um
  LEIA-ME de configuração. Para o Jira Cloud, a autenticação é Basic:
  `TICKET_AUTH=Basic <base64 de e-mail:token>` no `.env` (`TICKET_AUTH` envia o
  cabeçalho como está; `TICKET_TOKEN` envia `Bearer <token>`). O GLPI fica mais
  simples via integrador (n8n/Power Automate).
- **Pela IA:** com a IA online, basta pedir "abre um chamado disso"; a mesma
  janela de confirmação aparece antes do envio.

## Atalhos de comando

Para comandos que você digita toda hora: `/atalho sl = /rodar sessoes_lentas minutos=5`
cria o atalho e, daí em diante, basta digitar `/sl`. O que vier depois do atalho é
acrescentado no fim do comando (`/atalho ok = /modelo chamado_resolvido` e depois
`/ok cliente=Maria`). `/atalhos` lista, `/atalho remover sl` apaga. Os atalhos
ficam em `data/atalhos.txt` (um por linha, `nome = /comando`) e a equipe pode
compartilhar os seus em `<pasta da equipe>/atalhos.txt` (o local vence). Um atalho
nunca substitui um comando do SupAux e aparece no autocompletar. Errou o nome de
um comando? O SupAux sugere o mais parecido.

## Glossário e perguntas frequentes

A busca entende o jargão da equipe pelo glossário `data/glossario.txt` (criado
com exemplos na primeira execução): uma linha por grupo de termos equivalentes,
como `nf = nota fiscal = nfe` ou `bd = banco de dados`. Pesquisar "erro na NF"
também encontra documentos que só falam em "nota fiscal". Edite o arquivo ou use
`/sinonimo pdv = frente de caixa`; `/glossario` mostra o que vale. Com a pasta
da equipe configurada, `<pasta>/glossario.txt` também é usado.

`/frequentes` agrupa as perguntas parecidas feitas nos últimos 30 dias (pelo
histórico de conversas) e mostra as que mais se repetem, marcando as que já
receberam 👎. São as melhores candidatas a virar documento ou solução na base.

## Reescrever para o cliente

Clique com o botão direito numa resposta → **Reescrever para o cliente** (ou use
`/para-cliente <texto>`; `/para-cliente en <texto>` ou `es` para inglês ou espanhol): a IA transforma o texto técnico numa mensagem cordial,
sem jargão, SQL ou detalhes internos, com passos numerados quando houver. Os
dados pessoais continuam mascarados antes de ir para a IA; se algum marcador
como `[CPF]` aparecer, troque pelo dado real antes de enviar. Sem IA, use os
modelos prontos (`/modelos`).

## Painel do dia e backup

`/hoje` mostra num lugar só os atendimentos e avaliações do dia, os lembretes de
hoje (com os atrasados marcados) e a situação de cada monitor.

Menu da bandeja → **Fazer backup dos dados…** gera
`SupAux_backup_AAAA-MM-DD_HHMM.zip` na pasta escolhida, com histórico, notas,
consultas, modelos, base de conhecimento (com as soluções salvas), lembretes,
monitores, avaliações e as configurações (`configuracoes.json`). Para restaurar
num computador novo: extraia a pasta `data/` dentro da pasta do SupAux e use
Configurações → **Importar…** com o `configuracoes.json`. O `.env` (chave da
OpenAI e senhas) nunca vai no backup; o índice da busca é recriado sozinho.

## Notas por cliente

`/nota Padaria Silva | trocou o certificado digital em 01/10` registra uma nota
(com data e hora) em `data/notas/padaria_silva.md`, que também pode ser editado
à mão. `/cliente Padaria Silva` mostra as notas (as mais recentes primeiro) e as
conversas anteriores que citam o cliente; `/cliente` lista todos. Com a IA
online, ela consulta as notas quando você cita um cliente (dados pessoais
mascarados, como sempre).
No fim aparece o resumo de contato (quantas conversas, a primeira e o último contato,
com há quantos dias). Na lista de conversas aparece a duração de cada uma e o tempo total de
atendimento com o cliente (pausas de mais de 30 minutos não contam). O mesmo vale
para `/historico <termo>`.

### Acesso remoto pelo RGConnect

Cadastre a máquina do cliente numa nota comum: `/nota Padaria Silva | rgconnect: caixa01,
servidor01` (o nome da máquina no RGConnect ou o IP 100.64.x.x). Depois,
`/acessar Padaria Silva` confere se cada máquina responde na porta da Área de Trabalho
Remota e mostra um link que abre o `mstsc` já apontado para ela; o Windows pede usuário e
senha, que o SupAux não guarda. Nome sem ponto ganha o domínio do RGConnect
(`caixa01.rgconnect.internal`), que dá para trocar em Configurações → Geral, junto com o
endereço do painel. `/acessar` sem nome lista os clientes com máquina cadastrada.
Para funcionar, o RGConnect precisa estar ligado nos dois computadores, a Área de Trabalho
Remota ativada na máquina do cliente e o firewall do Windows liberando a rede 100.64.0.0/10.

## Monitores

Um monitor roda uma consulta salva de tempos em tempos e avisa na bandeja quando
algo aparece, por exemplo `/monitorar bloqueios 5m` ou
`/monitorar sessoes_lentas 10m minutos=5`. O aviso vem quando a consulta passa a
retornar linhas ou quando o resultado muda (com as primeiras linhas no chat), e
de novo quando volta a ficar vazia. Tudo passa pela mesma validação read-only;
se o banco estiver fora do ar, o monitor registra o problema sem encher a tela
de avisos. `/monitores` mostra a situação de cada um e `/monitores parar
bloqueios` desliga. Ficam em `data/monitores.json` (até 10 monitores).

## Relatório do mês

`/relatorio` resume o mês atual (`/relatorio anterior`, `/relatorio 09/2026` ou
`/relatorio setembro` para outros): atendimentos, perguntas, comandos e
consultas mais usados, avaliações 👍/👎, soluções salvas na base,
tempo de atendimento (total, média, mediana e o mais longo) e tokens consumidos. O tempo
soma os intervalos entre as mensagens de cada conversa; pausas de mais de 30
minutos não contam, então um chat esquecido aberto não vira horas. O `/hoje`
mostra o tempo do dia.

`/relatorio semana` faz o mesmo para os últimos 7 dias (`/relatorio semana anterior`
para os 7 dias antes desses), bom para a reunião semanal. O uso da IA fica de fora,
porque é contado por mês.

Os dois relatórios comparam com o período anterior (mês ou semana): atendimentos,
tempo médio e avaliações positivas, com ▲/▼ e a diferença.

Para mandar ao gestor: `/relatorio semana enviar gestor@empresa.com`. O texto do
relatório vai no corpo do e-mail e a planilha vai anexada, com a confirmação de envio
de sempre. Funciona também com o mês (`/relatorio anterior enviar ...`). Sem
destinatário, usa o padrão de Configurações → E-mail.

Em Configurações → Geral → **Meta de tempo por atendimento** (ex.: 20 min), o
relatório mostra quantos atendimentos ficaram dentro da meta ("14 de 20 (70%) em até
20 min").

**Pesquisa de satisfação.** O `/encerrar` monta um texto curto pedindo ao cliente uma nota
de 1 a 5 (com o link do formulário da empresa, se houver um em Configurações → Geral →
**Link da pesquisa de satisfação**; o link aceita `{analista}`, `{cliente}` e
`{atendimento}`). Quando ele responder, `/satisfacao 5 resolveu rápido` registra a nota
nesse atendimento. O `/relatorio` mostra a média do período (e um destaque quando ela fica
abaixo de 3,5), e o `/painel-equipe` mostra só a média e a quantidade de cada analista: os
comentários ficam com quem atendeu. Para não pedir nota, desmarque **Pedir nota de 1 a 5
ao cliente no /encerrar**.

Para classificar os atendimentos, marque a conversa com `/etiqueta urgente nf-e`
(`/etiqueta remover urgente` tira). O relatório conta as conversas e o tempo por
etiqueta, e a planilha ganha a coluna "Etiquetas". As etiquetas ficam no próprio
histórico da conversa.

Mostram também os horários de mais movimento (as 3 horas em que mais começam
atendimentos) e os atendimentos por dia da semana, para ajudar a montar a escala.

O relatório lista também os clientes com mais tempo de atendimento no mês (os
clientes das notas, `/nota`, citados pelo atendente na conversa).

`/relatorio anterior xlsx` (ou `csv`) salva também uma planilha com um atendimento
por linha (data, início, minutos, perguntas, 👍/👎, cliente, primeira pergunta e o arquivo
da conversa) em `data/exportacoes`. Usa só os dados locais (histórico, avaliações e uso da IA).

`/relatorio-base [mês]` mostra como a base de conhecimento foi usada no mês:
- os documentos que mais entraram nas respostas, com os 👍/👎 dessas respostas
  (e um alerta para os que têm mais 👎 que 👍, que podem estar desatualizados);
- os documentos que nunca foram usados;
- as perguntas para as quais a base não tinha nada;
- as lacunas abertas.

`/relatorio-base anterior xlsx` (ou `csv`) salva a planilha com uma linha por
documento em `data/exportacoes`. O registro de uso fica em `data/uso_base.jsonl`,
só neste computador, com a mesma retenção do histórico.

`/revisar-base` olha a base inteira, não só o mês, e lista o que merece revisão, os
mais urgentes primeiro: documentos com mais 👎 que 👍, documentos muito usados que não
são alterados há mais de um ano, documentos sem uso há mais de 6 meses (ou que nunca
entraram numa resposta) e documentos antigos pouco usados. Cada um vem com a data do
último uso, a data da última alteração do arquivo e a sugestão do que fazer.
`/revisar-base 3` muda o prazo para 3 meses e `/revisar-base xlsx` salva a lista
inteira em planilha. Só lê: nada é alterado nem apagado.

## Configurações da equipe

Em Configurações, **Exportar…** salva um arquivo `.json` com as configurações
(banco e perfis, pasta da equipe, IA, e-mail, domínios permitidos…). O colega
usa **Importar…**, confere a lista do que muda e confirma. Senhas e chaves não
vão no arquivo (continuam no `.env` de cada um), e atalhos, tema e fonte ficam
de fora por serem pessoais.

## Lembretes

`/lembrar 30m retornar ao cliente do chamado 123` cria um lembrete; também vale
`2h`, `1h30` ou um horário, como `/lembrar 14:30 conferir o backup`. Com a IA
online, basta pedir "me lembre de ver a fila em 15 minutos". No horário aparece
um aviso na bandeja e a mensagem no chat, mesmo com as notificações desligadas.
Os lembretes ficam em `data/lembretes.json`: se o SupAux estiver fechado na hora,
o aviso aparece ao abrir. `/lembretes` lista os pendentes e
`/lembretes cancelar 2` cancela.

## Segurança

- **Banco:** a consulta precisa ser uma única instrução SELECT (verificada por
  parser, inclusive dentro de CTEs). Também são bloqueados `SELECT INTO`,
  `FOR UPDATE` e funções como `pg_sleep`, `dblink` e `lo_*`. Além disso, a
  sessão abre como `read only` e sempre termina com rollback, com timeout e
  limite de linhas. Use um usuário com apenas `GRANT SELECT` mesmo assim.
- **LGPD:** antes de irem para a OpenAI, os resultados do banco e os trechos da base
  passam por um mascaramento. CPF, CNPJ, e-mail, telefone e cartão viram
  `[CPF]`, `m***@dominio` etc. CPF e CNPJ sem pontuação só são mascarados se os
  dígitos verificadores forem válidos. Cartão exige bandeira e o algoritmo de Luhn,
  para não mascarar IDs e protocolos. O que você vê localmente (`/sql`, `/rodar`,
  modo offline) não é alterado. Dá para desligar em Configurações → IA / RAG.
- **E-mail:** todo envio abre uma janela de confirmação com a prévia. É possível
  restringir os domínios de destino em Configurações → E-mail.
- **Segredos** ficam só no `.env` (`OPENAI_API_KEY`, `PG_PASSWORD`, `SMTP_USER`,
  `SMTP_PASSWORD`). As Configurações guardam apenas parâmetros não sensíveis.
- Com a IA online, trechos da base e resultados de consultas são enviados à
  OpenAI para compor a resposta.

## Uso em equipe (rede da empresa)

Cada analista instala o SupAux no próprio computador e todos apontam para a mesma
**pasta da equipe** (Configurações → IA / RAG → *Pasta da equipe*, ex.:
`\\servidor\SupAux`). Nela, tudo é opcional:

```
\\servidor\SupAux\
  base\                     documentos da base de conhecimento (aparecem como equipe:)
  consultas\  modelos\  roteiros\     consultas, respostas prontas e roteiros de todos
  glossario.txt  atalhos.txt
  notas\<cliente>\<analista>.md      notas de clientes (/nota), compartilhadas
  auditoria\<analista>_<pc>.jsonl     o que cada um consultou no banco
  versao.txt                versão publicada pela TI (aviso de atualização)
  configuracao_padrao.json  configurações da empresa, aplicadas em todos os computadores
```

- **Notas de clientes compartilhadas:** com a pasta configurada, `/nota` grava na pasta
  da equipe e `/cliente` mostra as notas de todos, com o nome de quem anotou. Cada
  analista escreve só no próprio arquivo (sem conflito na rede). Se a pasta estiver
  inacessível, a nota fica no computador e o SupAux avisa.
- **Auditoria central:** toda consulta ao banco (`/sql`, `/rodar` e as da IA) vai também
  para `auditoria\`, com analista, computador, banco, linhas e tempo (nunca os
  resultados), mesmo com o histórico pessoal desligado. `/consultas-executadas equipe
  [analista]` mostra a visão da equipe.
- **Aviso de versão nova:** a TI escreve a versão em `versao.txt` (1ª linha, ex.:
  `0.37.0`; as linhas seguintes são a mensagem, como onde baixar). Quem estiver com
  versão anterior vê o aviso ao abrir o SupAux.
- **Retenção (LGPD):** Configurações → Geral → *Apagar dados da equipe com mais de N dias*
  (ou `team_retention_days` na configuração padrão). Ao abrir, cada analista apaga só o
  que é seu: consultas antigas da própria auditoria e itens já lidos da própria caixa.
  Notas de clientes não são apagadas automaticamente.
- O nome do analista é o usuário do Windows (ou `SUPAUX_USUARIO` no `.env`).
- **Instalação padronizada:** `instalar.bat /equipe \\servidor\SupAux` liga o computador
  à pasta (grava `SUPAUX_EQUIPE` no `.env`). Ao abrir, o SupAux aplica a
  `configuracao_padrao.json` da equipe (exportada em Configurações → Exportar…) na
  primeira vez e sempre que a TI alterá-la, sem tocar nas preferências pessoais.
  `/equipe` mostra como o computador está ligado à equipe.
- **Guia completo para a TI** (pasta e permissões, usuário só leitura no banco, IA
  central, configuração padrão, distribuição, atualização e LGPD):
  [`docs/IMPLANTACAO.md`](docs/IMPLANTACAO.md).
- Para a IA central sem chave em cada máquina, use um gateway da empresa (Azure
  OpenAI, LiteLLM, Ollama…) em Configurações → IA / RAG → *Provedor compatível*.

## Licença (versão comercial)

A versão do repositório é **livre**: nenhuma licença é exigida. O build comercial embute a chave
pública do fornecedor (variável do GitHub `SUPAUX_LICENSE_PUBLIC_KEY`) e passa a exigir licença.

```
python scripts/emitir_licenca.py chaves --saida chaves                # uma vez; guarde a .privada.txt em segredo
python scripts/emitir_licenca.py emitir --chave chaves.privada.txt --cliente "Empresa X" \
        --plano equipe --vagas 10 --validade 2027-06-30 --saida licenca.json
```

O cliente ativa com `/licenca ativar licenca.json`, ou com a chave (`/licenca ativar SUPX-XXXX-XXXX-XXXX`) quando há servidor de licenças (`servidor_licencas/README.md`), ou a TI coloca `licenca.json` na pasta da equipe.
Renovar: `/licenca renovar` (link do Mercado Pago) e depois `/licenca atualizar`, ou pelo site (`/conta/`). O site é gerado por `python scripts/gerar_site.py` e servido pelo servidor de licenças.
Teste grátis: `/licenca teste` (14 dias, assinado pelo servidor, uma vez por computador).
Sem licença e sem servidor: 14 dias de teste local; 15 dias de aviso antes e 15 de tolerância depois do vencimento;
depois, banco, IA e equipe são bloqueados (manual, busca e notas locais continuam).

## Manual do usuário

O passo a passo com as telas do SupAux, em linguagem simples, está em
[`docs/manual/index.html`](docs/manual/index.html): abre no navegador, sem internet, e
pode ser impresso ou salvo em PDF. No programa: menu da bandeja → **Manual do usuário**
ou o comando `/manual`. As telas são geradas a partir das janelas reais com
`python scripts/gerar_manual.py` (rode de novo quando a interface mudar).

## Instalação

### Windows (recomendado)

1. Instale o [Python 3.12](https://www.python.org/downloads/) marcando **"Add python.exe to PATH"**.
2. Baixe o projeto (**Code → Download ZIP** no GitHub, ou `git clone`) e extraia, por exemplo em `C:\SupAux`.
3. Dê **duplo clique em `instalar.bat`**. Ele cria o ambiente `.venv`, instala as
   dependências, gera o `.env` e cria o atalho **SupAux** na área de trabalho e no menu Iniciar.
4. Abra pelo atalho. Na primeira vez, o SupAux pede a **chave da OpenAI**, com botão
   *Testar*. A chave fica só no `.env` local. É opcional: sem ela o app funciona em modo offline.

O `instalar.bat` é o mesmo script que o CI roda no Windows a cada PR. Para trocar a
chave depois, use o menu da bandeja → **Configurar chave da OpenAI…**. Banco e SMTP
ficam em **Configurações**.

### Manual (Windows, Linux ou macOS)

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # Linux/macOS: cp .env.example .env
```

Edite o `.env` (tudo é opcional) e ajuste host/banco/SMTP em **Configurações**.
O modelo (padrão `gpt-4.1-mini`) pode ser trocado sem reiniciar.

## Execução

| Comando | Comportamento |
|---|---|
| `python main.py` | Libera o terminal na hora e segue rodando na bandeja |
| Atalho **SupAux**, `pythonw main.py` ou duplo clique em `SupAux.pyw` | Windows, sem janela de console (o `.pyw` usa o `.venv` automaticamente) |
| `python main.py --foreground` | Fica preso ao terminal, com logs no console (debug) |
| `python main.py --show` | Já abre o chat ao iniciar |
| `python main.py --selftest arquivo.txt` | Testa o programa por dentro (sem IA nem bandeja), grava o resultado e sai |

Se o app já estiver aberto, iniciá-lo de novo só traz o chat para a frente
(instância única).

## Executável (.exe)

```bash
pip install pyinstaller
python scripts/build_exe.py
```

Gera `dist/SupAux/SupAux.exe`. Distribua a **pasta** `dist/SupAux` inteira. Ao lado
do executável ficam o `.env` (copie de `.env.example`) e `data/knowledge_base/`.

## Testes

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Os testes de integração com PostgreSQL rodam quando `SUPAUX_TEST_PG_HOST` está
definido. Nesse caso, prepare o banco antes com `tests/sql/setup_test_db.sql`.
O CI (GitHub Actions) faz isso automaticamente.

## Como usar

- **Duplo clique** no ícone da bandeja: abre o chat (perto do relógio).
- **Botão direito** no ícone: *Abrir Chat*, *Configurações*, *Sair*.
- **Perguntar sobre o texto copiado:** copie um erro, log ou e-mail do cliente
  (Ctrl+C) e use este item do menu da bandeja ou o atalho `Ctrl+Alt+Space`: o chat
  abre com o texto já citado, é só completar a pergunta. O atalho muda em
  Configurações → Geral (vazio = desligado).
- **📌 no topo do chat:** mantém a janela por cima das outras (útil ao lado do
  sistema do cliente). A escolha fica memorizada.
- **Não perturbe** (menu da bandeja): por 30 min, 1 h ou até amanhã às 8h, os
  lembretes, monitores e avisos não aparecem na tela; tudo continua indo para o
  chat e, ao terminar, um aviso diz quantos ficaram esperando.
- **Bolinha no ícone:** verde = IA online; amarela = modo offline (sem chave,
  sem crédito ou sem rede). Passe o mouse no ícone para ver o motivo.
- **Atalho global** `Ctrl+Shift+Space`: mostra/oculta o chat (configurável).
- **X** ou **Esc** na janela: oculta na bandeja, sem encerrar. Só *Sair* encerra.
- **Enter** envia, **Shift+Enter** quebra linha, **Ctrl+L** inicia nova conversa.
- **Botão direito** numa mensagem: *Copiar mensagem* (Markdown original), *Copiar
  seleção*, *Copiar tabela (para o Excel)* (resultado do banco separado por
  colunas), *Copiar código* (só o SQL/comando dos blocos de código) e, nas
  respostas, *Enviar por e-mail…* (pede destinatário e assunto; o envio passa pela
  janela de confirmação de sempre).
- **Configurações**: botões *Testar* validam OpenAI, banco e SMTP sem salvar nada.
- **Arraste arquivos ou pastas** para a janela do chat: os formatos suportados são
  copiados para `data/knowledge_base/importados/` e a base é reindexada. Arquivos
  `.log` são **analisados** em vez de importados (veja "Analisar um arquivo de log").
- **🙈 Ocultar dados pessoais na tela** (menu da bandeja ou **Ctrl+Shift+O**): para
  compartilhar a tela com o cliente. CPF, CNPJ, e-mail, telefone e cartões aparecem
  mascarados em todas as mensagens; *Copiar mensagem* continua copiando o texto
  real. Vale até desligar ou fechar o SupAux.
- **Ações rápidas** abaixo das respostas: depois de um resultado do banco,
  *📄 Exportar* e (no `/sql`) *💾 Salvar consulta*; depois de uma resposta,
  *✉ Para o cliente* e, se a pergunta citar um cliente que tem notas,
  *📝 Notas: <cliente>*.
- **Relatar problema do SupAux…** (menu da bandeja): pergunta o que aconteceu e
  gera `SupAux_problema_AAAA-MM-DD_HHMM.zip` para enviar ao responsável pela
  ferramenta, com o log do aplicativo, testes de IA/banco/e-mail e as
  configurações. Dados pessoais do log são mascarados e segredos (chave, senhas)
  removidos; nunca leva o `.env`, conversas, notas ou a base.
- **Rolagem:** enquanto você lê mensagens anteriores, o chat não pula para o fim;
  aparece o botão *↓ Novas mensagens*.
- **Tema:** escuro, claro ou *Automático (segue o Windows)* em Configurações → Geral.
- **↑/↓ no campo:** volta às mensagens anteriores, também as de execuções passadas
  (últimas 50, em `data/historico_campo.json`; desligar o histórico apaga o arquivo).
- **Ajuda:** `/ajuda` (ou **F1**) mostra os temas; `/ajuda banco`, `/ajuda atendimento`,
  `/ajuda email`, `/ajuda relatorios`, `/ajuda sistema` ou `/ajuda tudo` mostram os
  comandos com detalhes. Depois de atualizar o SupAux, o chat mostra uma vez o que
  mudou (o histórico completo está em `CHANGELOG.md` e em `/novidades tudo`).
- **Autocompletar:** ao digitar `/` aparece a lista de comandos com a descrição;
  depois de `/rodar `, `/modelo `, `/roteiro `, `/banco `, `/cliente ` ou `/nota `
  aparecem os nomes disponíveis. ↑/↓ escolhem, **Tab** (ou clique) completa, Esc
  fecha a lista.
- **Ctrl+F** localiza um texto na conversa (sem diferenciar acentos): Enter vai
  para a próxima ocorrência, Shift+Enter para a anterior, Esc fecha.
- **⤓ / Ctrl+S** exporta a conversa atual em HTML (abre no navegador) ou Markdown.

- **👍/👎** abaixo de cada resposta registra a avaliação em `data/feedback.jsonl`.
  O `/feedback` lista as perguntas mal respondidas, que são candidatas a ganhar um
  documento novo na base ou uma consulta salva.
- **Resposta pronta com a janela escondida:** aparece um aviso na bandeja, e
  clicar nele abre o chat.

Dados locais (fora do git): `data/feedback.jsonl`, `data/conversas/` (uma conversa por arquivo `.md`,
pode ser desligado em Configurações), `data/usage.json` (tokens por mês) e
`data/index/` (índice da base), `data/exportacoes/` (planilhas exportadas) e
`data/lembretes.json` (lembretes pendentes), `data/monitores.json` (monitores) e
`data/notas/` (notas por cliente).

Logs: `%APPDATA%\SupAux\SupAux\supaux.log` (Windows) ou
`~/.local/share/SupAux/SupAux/supaux.log` (Linux).

## Estrutura

```
main.py                 Ponto de entrada: segundo plano, instância única, logging
SupAux.pyw              Atalho Windows (sem console)
core/agent.py           HybridAgent: OpenAI + tools, fallback offline, comandos /
core/config.py          Preferências persistentes (QSettings), sem segredos
core/diagnostics.py     Testes de conexão (OpenAI, PostgreSQL, SMTP)
core/autostart.py       Início automático (registro do Windows / XDG no Linux)
core/usage.py           Contagem de tokens (sessão e mês)
core/envfile.py         Gravação pontual no .env (assistente de primeiro uso)
core/privacy.py         Mascaramento de dados pessoais (LGPD)
core/summary.py         Resumo do atendimento (com IA e sem IA)
core/feedback.py        Avaliações 👍/👎 e relatório de lacunas
core/history.py         Consulta às conversas salvas (/historico)
core/db_profiles.py     Perfis de banco (Produção, Homologação...)
core/templates.py       Modelos de resposta ao cliente (data/modelos)
core/export.py          Exportação do último resultado para .xlsx/.csv (/exportar)
core/reminders.py       Lembretes (/lembrar, /lembretes) em data/lembretes.json
core/solutions.py       Salvar resposta na base e /salvar-consulta
core/monitors.py        Monitores de consultas salvas (/monitorar, /monitores)
core/report.py          Relatório do mês (/relatorio)
core/notes.py           Notas por cliente (/nota, /cliente)
core/remote_access.py   Acesso remoto pelo RGConnect (/acessar)
core/dictation.py       Transcrição do ditado por voz (IA ou faster-whisper local)
core/backup.py          Backup dos dados em .zip (sem o .env)
rag/glossary.py         Glossário de sinônimos da busca (/glossario, /sinonimo)
core/logs.py            Análise de arquivos de log (/log)
core/completion.py      Autocompletar de comandos e nomes no campo de mensagem
gui/screen_capture.py   Captura de uma área da tela para anexar (📷)
gui/screen_recorder.py  Gravação da tela em vídeo MP4 (⏺)
core/recordings.py      Nomes, descrição e retenção das gravações
rag/web_import.py       Importação de páginas web para a base (/importar-url)
core/help.py            Ajuda dos comandos por tema (/ajuda)
core/whatsnew.py        Novidades da versão (/novidades) a partir do CHANGELOG.md
core/llm_config.py      OpenAI ou servidor compatível (Ollama, LM Studio, Azure…)
core/problem_report.py  Relato de problema do SupAux (.zip sem dados sensíveis)
core/aliases.py         Atalhos de comando personalizados (/atalho, /atalhos)
core/tickets.py         Abertura de chamado por webhook (/chamado)
core/conversation_export.py  Conversa salva em HTML/Markdown (/salvar-conversa)
core/sql_explain.py     Explicação de consultas e do plano do banco (/explicar-sql)
core/db_compare.py      Comparação de uma consulta entre dois bancos (/comparar)
core/db_health.py       Check-up do PostgreSQL pelas views de estatística (/saude-banco)
core/value_search.py    Busca de um valor em todas as tabelas (/onde-esta)
core/query_log.py       Registro das consultas executadas (/consultas-executadas)
core/manual.py          Manual do usuário (/manual e menu da bandeja)
core/team.py            Uso em equipe: analista, auditoria central, aviso de versão
core/team_panel.py      Painel do gestor (/painel-equipe)
core/handoff.py         Caixa de entrada da equipe (/passar, /lembrar-para, /recebidos)
docs/manual/            Manual do usuário (index.html + telas em img/)
scripts/gerar_manual.py Gera as telas do manual a partir das janelas reais
scripts/configurar_equipe.py  Liga o computador à pasta da equipe / cria a estrutura da pasta
docs/IMPLANTACAO.md     Guia de implantação na empresa (TI)
data/roteiros/          Roteiros de diagnóstico (/roteiros, /roteiro)
gui/tray_app.py         QSystemTrayIcon, menu de contexto, atalho, notificações
gui/chat_window.py      Janela de chat; o agente roda numa QThread
gui/settings_dialog.py  Diálogo de configurações
gui/hotkey.py           Atalho global de teclado (pynput)
gui/theme.py            Tema escuro (QSS) + ícone desenhado via QPainter
gui/setup_wizard.py     Assistente de primeiro uso (chave da OpenAI)
gui/background.py       Execução de tarefas bloqueantes fora da thread da GUI
tools/database_tools.py Validação SQL read-only + execução segura no PostgreSQL
tools/email_tools.py    SMTP com validação, domínios permitidos e confirmação
tools/saved_queries.py  Consultas salvas em data/consultas (/consultas, /rodar)
rag/ingestion.py        Ingestão incremental, chunking, cache de embeddings
rag/retrieval.py        Busca híbrida BM25 + vetores (RRF)
data/knowledge_base/    Manuais, notas de versão e scripts SQL a indexar
scripts/build_exe.py    Build do executável (PyInstaller)
instalar.bat            Instalador para Windows (venv, dependências, .env, atalhos)
scripts/criar_atalho.ps1  Atalhos na área de trabalho e no menu Iniciar
tests/                  pytest (SQL, RAG, agente, e-mail, GUI, PostgreSQL real)
.github/workflows/      CI
```
