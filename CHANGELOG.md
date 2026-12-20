# Novidades do SupAux

## 0.103.0
- **Acompanhe a versão do NCA ADM de cada cliente.** `/versao Padaria Silva 4.2.15` anota a versão (fica como nota comum do cliente: a nota mais nova vale, e `/nota Padaria Silva | versão: 4.2.15` também serve). `/versao Padaria Silva` mostra a versão dele.
- **Quem está desatualizado.** `/versao referencia 4.3.0` define a versão que todos deveriam ter (vale para a equipe). `/versao` lista os clientes do mais atrasado ao mais novo, com 🔴 para os que estão abaixo da referência; `/versao desatualizados` mostra só eles. O `/cliente` também mostra a versão e a situação.
- O nome do sistema acompanhado fica em **Configurações → Geral** (padrão NCA ADM).

## 0.102.0
- **Implantação por cliente.** `/implantacao Padaria Silva começar` abre a lista de passos da implantação para o cliente; `/implantacao Padaria Silva feito 3 4` marca passos (com quem fez e quando; `desfazer 3` desmarca) e `/implantacao Padaria Silva` mostra a lista com o progresso. Quando o último passo é marcado, a conclusão fica anotada nas notas do cliente.
- **`/implantacao`** sozinho mostra todos os clientes em implantação, do mais atrasado ao mais adiantado, com o próximo passo de cada um, e os já concluídos. O `/cliente` também mostra o progresso.
- **A lista de passos é da equipe.** O SupAux traz uma lista padrão (contrato, certificado, banco, instalação, cadastros, tributação, periféricos, homologação, NFC-e em produção, TEF, acesso remoto, treinamento e acompanhamento). Para usar a sua, crie `implantacao.txt` na pasta da equipe com um passo por linha; `/implantacao modelo` mostra a lista em uso. Cada cliente guarda a lista do dia em que começou.
- O progresso fica no banco do SupAux ou na pasta da equipe, para todos verem.

## 0.101.0
- **Visitas presenciais.** `/visita Padaria Silva 22/12 14:00 trocar o servidor` agenda a visita (também `hoje` e `amanhã`) e cria um lembrete **1 hora antes** para quem agendou (o tempo fica em **Configurações → Geral**). `/visita cancelar 3` cancela.
- **Tempo no local.** Ao chegar no cliente, `/visita chegar` (ou `/visita chegar Padaria Silva`, para uma visita sem agendamento); ao sair, `/visita sair o que foi feito`. O SupAux mede o tempo no local, anota a visita nas notas do cliente e soma esse tempo no **banco de horas** (`/horas`).
- **`/visitas`** mostra as próximas visitas da equipe, quem está num cliente agora e o tempo no local do mês. O `/relatorio` do mês ganha a linha **Visitas presenciais** e o `/cliente` mostra a próxima e a última visita.
- As visitas são da equipe: ficam no banco do SupAux ou na pasta da equipe (sem nenhum dos dois, só neste computador).

## 0.100.0
- **Loja caiu no RGConnect? O atendimento já abre com o cliente certo.** Cole no chat o aviso do RGConnect de máquina ou rede offline (ou use `/loja-caiu <aviso>`): a conversa vira o atendimento daquela loja, com o cliente encontrado nas notas, as últimas notas dele e os próximos passos (rede inteira fora costuma ser internet ou energia; `/acessar` confere se a máquina voltou).
- **Pelo Telegram, sem estar no computador.** Ligue **Configurações → Celular → Abrir atendimento com avisos do RGConnect** e encaminhe o aviso para o bot do SupAux. Ele abre um atendimento novo no histórico (sem mexer na conversa que estiver aberta), avisa no chat com o `/continuar` pronto e responde no Telegram para qual cliente abriu. Só os chats autorizados são atendidos, e nenhum comando roda pelo Telegram: o bot só reconhece o texto do aviso. Funciona mesmo com as perguntas pelo Telegram desligadas.
- **Como o SupAux acha o cliente:** uma nota `rede rgconnect: Padaria Centro` com o nome da rede no RGConnect, as máquinas já cadastradas para o `/acessar` (`rgconnect: caixa01`) ou o nome do cliente dentro do nome da rede. Sem nenhum deles, o atendimento abre com o nome da rede e o SupAux mostra a nota para anotar.

## 0.99.0
- **Escala de plantão.** `/plantao 24/12 ana` coloca a Ana de plantão no dia 24 (também `hoje`, `amanhã` ou um período: `/plantao 24/12 a 31/12 joao`); `/plantao sábado maria` vale para todo sábado sem escala própria; `/plantao eu` é você hoje; `/plantao remover 24/12` tira. `/plantao` sozinho mostra quem fica hoje e nos próximos 7 dias.
- **Fora do horário, só quem está de plantão recebe no celular.** Fora do horário de atendimento (padrão **seg-sex 08:00-18:00**, em **Configurações → Celular**; dá para ter mais de uma faixa, como `seg-sex 08:00-18:00; sab 08:00-12:00`), os avisos de monitores, SEFAZ, certificados, prazos e banco de horas e os recados da equipe vão só para o celular de quem está de plantão naquele dia. Lembretes continuam indo para quem criou. Dia sem ninguém na escala: todo mundo recebe, como antes.
- A escala é da equipe: fica no banco do SupAux ou na pasta da equipe (sem nenhum dos dois, só neste computador). Os nomes são os mesmos do `/quem`. O `/celular` mostra o horário usado.

## 0.98.0
- **Banco de horas por cliente.** `/horas Padaria Silva 10h` anota as horas contratadas por mês (fica como nota comum do cliente; `/horas Padaria Silva padrão` tira). O SupAux soma o tempo dos atendimentos do mês que citam o cliente, medido como no `/relatorio` (pausas de mais de 30 minutos não contam).
- **`/horas`** mostra todos os clientes com banco de horas: contratado, usado, quantos atendimentos e quanto falta (`/horas anterior` para o mês passado); `/horas Padaria Silva` mostra só ele. O `/cliente` e o `/relatorio` do mês também mostram o uso.
- Com o banco do SupAux, a soma é da **equipe toda** (só o tempo: o conteúdo das conversas continua só com quem atendeu); sem ele, dos atendimentos deste computador.
- **Aviso perto do limite.** O SupAux confere de hora em hora e avisa no chat, na bandeja e no celular quando o cliente passa de **80%** das horas e quando estoura, uma vez cada por mês. A porcentagem fica em **Configurações → Geral** (`não avisar` desliga).

## 0.97.0
- **`/cnpj`: a empresa está ativa?** `/cnpj 11.222.333/0001-81` confere o dígito verificador e consulta os dados públicos da Receita: razão social, nome fantasia, **situação cadastral** (com a data e o motivo quando não está ativa), abertura, atividade principal, porte, se é do **Simples Nacional** ou MEI (o que define CSOSN ou CST na nota) e o endereço. Sócios não aparecem.
- `/cnpj Padaria Silva` usa o CNPJ anotado nas notas do cliente (`/nota Padaria Silva | cnpj: ...`). Com um **CPF**, o SupAux só confere o dígito: CPF nunca é consultado em lugar nenhum.
- A consulta vai para a **BrasilAPI** (pública e gratuita), levando só o CNPJ, e só quando você usa o comando. A resposta fica guardada neste computador por 7 dias; sem internet, o SupAux mostra a última consulta e diz de quando é. Para trocar o serviço ou desligar a consulta (fica só o dígito): **Configurações → Fiscal → Consulta de CNPJ**.

## 0.96.0
- **`/chave`: o que a chave de acesso diz.** Cole as 44 posições da chave de uma NF-e, NFC-e, CT-e ou MDF-e (com ou sem espaços, ou o texto onde ela aparece) e o SupAux separa UF, ano e mês, CNPJ do emitente, modelo, série, número, tipo de emissão (normal ou qual contingência) e código numérico.
- Confere o **dígito verificador** e, se estiver errado, mostra qual seria o certo (é a rejeição 236). Também confere o dígito do CNPJ, reconhece emitente com CPF e já aceita o **CNPJ alfanumérico**.

## 0.95.0
- **`/rejeicao 539`: o que a SEFAZ quis dizer.** Uma tabela que funciona sem internet com os códigos de retorno mais comuns da NF-e e da NFC-e (duplicidade, schema, certificado, NCM, totais, troco, QR Code, consumo indevido...), cada um com a causa e a correção que mais resolve no suporte. `/rejeicao duplicidade` procura pelo texto; `/rejeicao` sozinho mostra os mais comuns.
- **A equipe completa a tabela.** Um arquivo `rejeicoes.txt` na pasta da equipe (uma linha por código: `539 | texto | correção`) acrescenta códigos ou troca a correção para todos; `data\rejeicoes.txt` vale só neste computador.
- O `/xml` de uma nota recusada já traz a correção junto do código, e sem IA uma pergunta como "deu rejeição 539" responde primeiro pela tabela.

## 0.94.0
- **`/xml`: o que tem no XML da nota.** Arraste o XML de uma **NF-e** ou **NFC-e** para a janela do chat (ou use `/xml C:\caminho\nota.xml`) e o SupAux mostra emitente, destinatário, valores, impostos, forma de pagamento, a chave de acesso e o protocolo da SEFAZ, em português.
- Logo abaixo vem o que costuma dar rejeição: soma dos itens diferente do total, pagamento que não fecha, CNPJ, CPF ou código de barras (GTIN) com dígito errado, NCM ou CFOP fora do formato, chave que não bate com os dados da nota (ou com dígito verificador errado), nota de homologação, sem assinatura, sem QR Code (NFC-e) ou sem protocolo. Quando a SEFAZ recusou, o código e o motivo aparecem no topo.
- Tudo é lido no próprio computador: o XML não vai para a IA nem para a internet. XML que não é de nota (evento de cancelamento, CF-e SAT, CT-e) recebe uma explicação curta; os outros arquivos .xml arrastados continuam indo para a base de conhecimento, como antes.

## 0.93.0
- **Perguntas pelo Telegram.** O bot dos avisos (`/celular`) agora também responde: mande uma pergunta em texto pelo celular e o SupAux responde usando a **base de conhecimento**, com as fontes. Ligue em **Configurações → Celular → Responder perguntas pelo Telegram**. O SupAux precisa estar aberto no computador; ele confere as mensagens de minuto em minuto.
- **Só conversas autorizadas** recebem resposta: os ids em **Chats autorizados** (vazio = só o id dos avisos). Para outra conversa, o bot diz que ela não está autorizada e mostra o id, para quem quiser liberar.
- Por lá **só a base responde**: nenhum comando roda pelo Telegram (nada de `/sql`, `/nota`, `/lembrar`...), a IA não recebe as ferramentas de banco, notas ou conversas, e nenhum atendimento é lido. Com "mascarar dados pessoais" ligado, a pergunta vai mascarada para a IA e a resposta sai mascarada. Sem IA, o bot manda os trechos da base.
- **`/telegram`** mostra se está ligado, quem pode perguntar e quantas perguntas foram respondidas.

## 0.92.0
- **Relatório mensal automático.** No dia 1, o `/relatorio` do mês que passou sai sozinho: por **e-mail** (o relatório no corpo e a planilha com um atendimento por linha anexada), por um **resumo no celular** (Telegram/WhatsApp do `/celular`) ou pelos dois. Ligue em **Configurações → E-mail / Chamados → Relatório mensal automático** e escolha o destinatário (vazio = o destinatário padrão).
- Esse envio não pede confirmação a cada mês: ligar a opção é a confirmação. Os domínios permitidos do e-mail continuam valendo. Se o computador estiver desligado no dia 1, sai na primeira vez que o SupAux abrir depois; se falhar, tenta de novo de hora em hora e avisa no chat. O primeiro sai no dia 1 seguinte a ligar a opção.
- **`/relatorio automatico`** mostra como está e qual foi o último enviado; **`/relatorio automatico agora`** manda já o do mês passado (o e-mail pede confirmação, como sempre).

## 0.91.0
- **Prazo de atendimento por cliente.** A meta geral continua em Configurações → Geral, e agora um cliente pode ter o próprio prazo: `/prazo Padaria Silva 30 min` (ou `1h30`, `2h`). Ele fica guardado como nota comum do cliente; `/prazo Padaria Silva padrão` volta para a meta geral, `/prazo Padaria Silva` mostra e `/prazo` lista todos.
- Quando a conversa cita um cliente com prazo próprio, o cabeçalho (`⏱ 25 min / prazo Padaria Silva 30 min`), o `/encerrar` e o `/relatorio` (linha **Prazo por cliente**) usam esse prazo. Sem cliente citado, vale a meta geral, como antes.
- **Aviso perto do prazo.** O SupAux avisa no chat, na bandeja e no celular (`/celular`, junto com os monitores) quando o atendimento passa de 80% do prazo e quando estoura, uma vez cada por atendimento. A porcentagem fica em **Configurações → Geral** (`não avisar` desliga). Vale também para a meta geral.

## 0.90.0
- **Vencimento do certificado digital de cada cliente.** Anote a validade numa nota comum: `/nota Padaria Silva | certificado: vence 15/03/2027`. Quando o cliente renovar, uma nota nova com a data nova vale no lugar da antiga.
- **`/certificados`** lista todos, do que vence primeiro ao último, com quantos dias faltam (`/certificados 60` mostra só os próximos 60 dias). O `/cliente` também mostra a validade.
- O SupAux confere uma vez por dia e avisa no chat, na bandeja e no celular (`/celular`, junto com os monitores) quando faltam **30 e 7 dias** e no dia do vencimento. Cada aviso sai uma vez só. Os dias de antecedência ficam em **Configurações → Fiscal**.

## 0.89.0
- **`/sefaz`: a SEFAZ está no ar?** Mostra a situação da **NF-e** pelo Portal Nacional da NF-e (a bolinha verde, amarela ou vermelha de cada serviço da UF) e confere se o servidor da **NFC-e** da SEFAZ responde. O padrão é Goiás; a UF fica em **Configurações → Fiscal**. Sem o certificado digital do cliente, isso é o que dá para ver de fora: o serviço de status de verdade exige certificado.
- **`/sefaz vigiar`** confere sozinho a cada 10 minutos (`/sefaz vigiar 30` muda o intervalo) e avisa no chat, na bandeja e no celular (`/celular`, junto com os monitores) quando a NF-e ou a NFC-e cair, ficar instável ou voltar. `/sefaz parar` desliga. Se nem o portal nem o servidor responderem, o mais provável é a internet daqui: aí ele não avisa nada.

## 0.88.0
- **Ditado por voz no chat.** O botão 🎤 ao lado da caixa de mensagem grava a sua voz (até 2 minutos; clique de novo para parar) e escreve o texto na caixa. Você confere e envia: nada sai sozinho.
- A transcrição usa a IA configurada (Whisper da OpenAI ou o servidor compatível); o áudio é enviado só para isso e o arquivo é apagado em seguida. Para ditar **sem internet**, instale o pacote opcional `faster-whisper` e informe o modelo (ex.: `small`) em **Configurações → Geral**: aí o áudio não sai do computador.
- Sem IA e sem o modelo local, o botão explica por que não dá para ditar. O **`/diagnostico`** mostra qual caminho será usado, e **Testar ditado** nas Configurações faz o mesmo antes de salvar.

## 0.87.0
- **`/acessar`: entrar na máquina do cliente pelo RGConnect.** Cadastre a máquina numa nota comum, como `/nota Padaria Silva | rgconnect: caixa01` (o nome no RGConnect ou o IP 100.64.x.x; dá para listar mais de uma separadas por vírgula). `/acessar Padaria Silva` confere se cada máquina responde e mostra um link que abre a **Área de Trabalho Remota** já apontada para ela. O Windows pede usuário e senha da máquina: o SupAux não guarda senha nem conecta sozinho.
- Quando a máquina não responde, a resposta diz o provável motivo (nome não encontrado, RGConnect desligado, Área de Trabalho Remota desativada ou firewall bloqueando a rede 100.64.0.0/10). `/acessar` sem nome lista os clientes com máquina cadastrada.
- Em **Configurações → Geral**: o domínio que completa o nome da máquina (padrão `rgconnect.internal`) e, opcional, o endereço do painel do RGConnect, mostrado junto.

## 0.86.0
- **`/revisar-base`: o que da base merece revisão.** Lista, dos mais urgentes para os menos, os documentos com mais 👎 que 👍, os muito usados que não são alterados há mais de um ano, os sem uso há mais de 6 meses (ou que nunca entraram numa resposta) e os antigos pouco usados. Cada um vem com o último uso, a data em que o arquivo foi alterado e a sugestão do que fazer (corrigir, conferir, melhorar o título ou arquivar).
- `/revisar-base 3` olha 3 meses em vez de 6; `/revisar-base xlsx` (ou `csv`) salva a lista inteira em planilha. O comando só lê: nenhum documento é alterado ou apagado.

## 0.85.0
- **Prints lidos mesmo sem IA.** No modo offline, se o **Tesseract OCR** estiver instalado no computador (opcional e gratuito), o SupAux lê o texto do print colado ou capturado, mostra o que entendeu e busca esse texto na base de conhecimento e nas suas conversas anteriores. Tudo roda no próprio computador: a imagem não sai da máquina. Sem o Tesseract, segue como antes: avisa e pede o texto do erro.
- Em **Configurações → Geral** dá para informar onde o Tesseract está (vazio = procura sozinho no PATH e nas pastas de instalação do Windows) e testar com **Testar OCR**. O **`/diagnostico`** mostra se ele foi encontrado e com quais idiomas.

## 0.84.0
- **Pesquisa de satisfação do cliente.** O `/encerrar` agora monta um texto curto, pronto para copiar, pedindo ao cliente uma nota de 1 a 5. Se a empresa tiver um formulário, coloque o link em **Configurações → Geral → Link da pesquisa de satisfação** (aceita `{analista}`, `{cliente}` e `{atendimento}`). Para não pedir nota, desmarque a opção logo acima.
- **`/satisfacao 5 resolveu rápido`** registra a nota do cliente no último atendimento encerrado; **`/satisfacao`** sozinho mostra a sua média e as últimas respostas.
- O **`/relatorio`** (mês e semana) ganha a linha **Satisfação do cliente** com a média do período, e um destaque quando ela fica abaixo de 3,5. O **`/painel-equipe`** mostra a média e a quantidade de respostas de cada analista: só os números, os comentários ficam com quem atendeu (LGPD). O `/meus-dados` e o backup também incluem as notas.

## 0.83.0
- **Avisos no celular pelo Telegram e/ou WhatsApp.** Lembretes que tocam, monitores que encontram algo e recados da equipe (`/avisar-equipe` e atendimentos passados para você) chegam também no celular, para quando você sai de perto do computador. Configure em **Configurações → Celular**: Telegram por um bot seu, WhatsApp pela CallMeBot (grátis, para o seu próprio número) ou pela Evolution API (servidor da empresa). Token e chave ficam só no `.env` (`SUPAUX_TELEGRAM_TOKEN`, `SUPAUX_WHATSAPP_API_KEY`), nunca nas configurações, no backup ou no relato.
- Durante o **Não perturbe** nada vai para o celular; quando ele termina, chega um resumo com quantos avisos esperam no chat. Com "mascarar dados pessoais" ligado, CPF, e-mail e telefone saem mascarados, e dos monitores só vai a primeira linha (nunca os dados do banco).
- **`/celular`** mostra a configuração e o que falta; **`/celular testar`** manda uma mensagem de teste. O `/diagnostico` também mostra a situação dos avisos.

## 0.82.0
- **O `/relatorio` agora diz o que merece atenção.** Abaixo da tabela aparece um bloco **Destaques**, em frases curtas, só quando há algo relevante: o volume de atendimentos subiu ou caiu bastante, o tempo médio mudou, uma etiqueta domina os atendimentos (sinal de que falta um documento ou roteiro), poucos atendimentos ficaram dentro da meta, ou muitas avaliações foram negativas. Em período tranquilo o bloco nem aparece. Vale para o mês e para a semana.

## 0.81.0
- **`/frequentes criar <nº>`:** monta o rascunho de um documento para a base a partir de uma pergunta frequente, já com todas as formas em que ela foi feita. A lista do `/frequentes` passa a ser numerada. Fecha o ciclo "vejo o que mais perguntam → viro documento na base", sem precisar de IA.
- Versão do PyQt6 travada em 6.12.0: o runtime 6.12.1 (recém-lançado) travava ao abrir a janela em alguns ambientes. Quem instala do zero pega a versão estável.
- Correção na atualização automática no Windows: a extração do pacote deixou de depender de uma sobrecarga que não existe no Windows PowerShell 5.1 (o padrão do Windows). O auto-update voltou a funcionar nessas máquinas.

## 0.80.0
- **`/cliente` mostra os assuntos recorrentes do cliente:** as etiquetas mais usadas nos atendimentos que citam aquele cliente (ex.: "nf-e (3), certificado (2)"). Ajuda a ver num relance com o que ele mais abre chamado, junto das notas e do histórico que já apareciam.

## 0.79.0
- **No modo offline (sem IA), o SupAux agora também busca a resposta nas suas conversas anteriores.** Quando a base de conhecimento não tem o assunto, ele mostra um atendimento seu parecido, com um trecho do que foi respondido e o `/continuar` pronto. Antes só dizia "não encontrei nada". Dá para reaproveitar a solução mesmo sem OpenAI configurada.

## 0.78.0
- **`/tabela` sugere nomes parecidos** quando o nome não existe ("Não encontrei `usuario`. Você quis dizer `usuarios`?"). Menos ida e volta no `/tabelas`.
- **`/sql!`** repete a última consulta — útil para reconferir um número depois de uma ação no sistema do cliente.
- **`/rodar` mostra quais parâmetros faltam**, com um exemplo pronto (`/rodar por_login login=…`) e a descrição da consulta, em vez de um aviso genérico.
- **Resultado no limite de linhas** agora lembra, com uma linha discreta, de usar `/exportar` para a planilha completa e onde fica o limite.

## 0.77.0
- **`/solucao [título]`:** salva a última resposta do chat como documento na base de conhecimento (na base da equipe, se houver), já valendo nas buscas. Transforma o atendimento em conhecimento sem tirar a mão do teclado — antes só dava pelo clique direito na resposta. Revise o texto quando puder.
- **`/procurar` mostra um trecho do que já foi respondido** nas conversas anteriores, não só a primeira pergunta. Fica fácil ver "já resolvi isso, veja o que falei".
- **`/nova`:** começa um atendimento novo pelo teclado (a conversa anterior fica no histórico). O botão ⟲ no topo continua fazendo o mesmo e ainda limpa a tela.

## 0.76.0
- **`/quem`:** quem da equipe está com o SupAux aberto agora (🟢 online, 🌙 ausente, ⚪ visto há… ). Precisa do banco do SupAux. Só mostra se o SupAux está aberto, nunca o que a pessoa está fazendo.
- **`/ausente almoço até 13:30`** (ou `/ausente reunião 1h`) avisa os colegas que você saiu. Com hora marcada, volta sozinho; sem hora, `/voltei`. O `/passar` e o `/lembrar-para` avisam quando o colega está ausente ou com o SupAux fechado.
- **`/avisar-equipe <recado>`:** o mesmo recado para todos os colegas de uma vez (ex.: "servidor de NF-e fora do ar desde 14h"). Chega como 📢 aviso na caixa de entrada, pelo banco ou pela pasta da equipe.
- **`/encerrar [etiquetas]`:** fecha o atendimento com o tempo, se ficou dentro da meta e as etiquetas (`/encerrar resolvido` já etiqueta). A próxima mensagem começa um atendimento novo no histórico.
- **`/historico #urgente`:** filtra as conversas pela etiqueta. Combina com termo e período (`/historico #nf-e semana`) e soma o tempo de atendimento.
- **`/modelo` preenche sozinho** o `{analista}` e o `{cliente}`. O cliente só entra quando a conversa cita exatamente um cliente das notas; o que você passar no comando continua valendo mais.
- **`/painel-equipe`** mostra os clientes que mais voltaram no período, a partir dos atendimentos que citam cada cliente.
- **`/meus-dados`:** o que o SupAux guarda sobre você, desde quando, quem mais vê cada coisa e por quanto tempo fica guardado (LGPD), com o caminho para levar uma cópia.

## 0.75.0
- **Atendimento parecido:** na primeira pergunta de uma conversa, se você já atendeu algo bem parecido, o SupAux avisa quando foi e como retomar (`/continuar 2026-11-03_090000`). `/parecidos` lista os mais próximos a qualquer momento, com a semelhança em %.
- **Cliente recorrente:** quando a conversa cita um cliente das notas que já procurou o suporte 2 vezes ou mais nos últimos 7 dias, aparece um alerta ("pode ser o mesmo problema voltando"). Com o banco do SupAux, conta também os contatos com colegas, só a quantidade.
- **`/adiar` (soneca):** adia o lembrete que acabou de tocar, 10 min por padrão (`/adiar 30`, `/adiar 14:30`), ou um pendente da lista (`/adiar #3 1h`). O aviso do lembrete já traz o atalho.
- **Lembrete ligado ao atendimento:** um lembrete criado no meio de uma conversa, quando toca, traz o `/continuar` pronto para voltar a ela. `/continuar` passa a aceitar o nome da conversa, além do número.
- **Tempo do atendimento no cabeçalho do chat** (⏱ 12 min), comparado com a meta das Configurações (⚠ quando passa dela). Pausas de mais de 30 min não contam, como no `/relatorio`.
- **`/nota desfazer`** apaga a sua última nota (cliente errado, erro de digitação). As notas dos colegas não são tocadas.
- **`/hoje`** mostra também o que colegas mandaram para você (`/passar`, `/lembrar-para`).
- **`/diagnostico`** testa o banco do SupAux e avisa se há arquivos esperando para entrar nele.
- **Autocompletar com os nomes dos colegas** no `/passar` e no `/lembrar-para`.
- **A janela não trava mais esperando o banco do SupAux:** a conexão com o servidor é feita em segundo plano, ao abrir e ao salvar as Configurações. Com o servidor distante ou fora do ar, a janela não congela mais. O `/continuar` também ficou mais rápido com o banco: busca só as conversas mais recentes.

## 0.74.0
- O SupAux volta para o banco sozinho: se ele estava fora do ar na abertura (ou caiu no meio do dia), o SupAux tenta de novo a cada minuto e, quando responde, volta a gravar nele e importa o que ficou em arquivo nesse meio-tempo. Não precisa mais reabrir. A conversa em andamento continua a mesma.
- O cabeçalho do chat mostra onde os dados estão indo: **🗄 banco** ou **⚠ banco fora (usando arquivos)**.
- O backup (menu da bandeja → Fazer backup) leva também uma cópia dos seus dados do banco, na pasta `banco/` do zip. E `/armazenamento exportar` salva essa mesma cópia em `data\exportacoes\`, no formato dos arquivos de `data\`, para guardar, conferir ou restaurar.
- `/armazenamento` avisa quando há arquivos gravados com o banco fora do ar esperando para entrar nele.
- `/painel-equipe` com o banco do SupAux mostra, por analista, os atendimentos, o tempo de atendimento e as avaliações 👍/👎. Só números: o conteúdo das conversas continua visível apenas para quem atendeu.

## 0.73.0
- Com o banco do SupAux configurado, `/passar`, `/lembrar-para` e `/recebidos` passam pelo banco: não precisa mais de pasta compartilhada. O colega recebe ao abrir o SupAux ou na hora, pelo aviso da bandeja, e o que ficou em arquivo na pasta da equipe entra na caixa do banco sozinho.
- O `/painel-equipe` lê as notas e as consultas do banco (de todos os analistas), também sem a pasta da equipe, e a checagem de "quem já usou o SupAux" vem do banco.
- Sem banco, nada muda: a pasta da equipe continua funcionando como antes.

## 0.72.0
- Os dados do próprio SupAux podem ficar em um banco PostgreSQL (o servidor central da equipe) em vez de arquivos. Configure em **Configurações → Banco do SupAux** (host, porta, banco, usuário, schema) e ponha a senha em `SUPAUX_APP_DB_PASSWORD` no `.env`. É um banco à parte do banco do cliente: a IA e os comandos `/sql` e `/rodar` nunca chegam nele.
- O SupAux cria o schema e as tabelas sozinho e as atualiza nas versões novas (migrações numeradas, seguras mesmo com vários analistas abrindo ao mesmo tempo). O passo a passo para o administrador está em `docs/BANCO_DE_DADOS.md`.
- `/armazenamento` mostra onde os dados estão e quantas linhas há em cada tabela; `/armazenamento testar` confere a conexão e `/armazenamento migrar` importa os arquivos antigos de `data\` sem repetir o que já entrou.
- Já vão para o banco: lembretes (cada analista com a sua numeração), avaliações 👍/👎, uso da base de conhecimento, uso da IA por mês e as lacunas encerradas. Na abertura, os arquivos antigos (`lembretes.json`, `feedback.jsonl`, `uso_base.jsonl`, `usage.json`, `lacunas.json`) entram sozinhos e ficam guardados em `data\\importados\\`, sem apagar nada.
- Também no banco: notas de clientes (agora compartilhadas por todos os analistas, com o nome de quem anotou), monitores, atalhos e as consultas executadas. A auditoria de `/consultas-executadas equipe` passa a vir do banco, sem precisar da pasta da equipe, e a retenção em dias das configurações apaga só as suas linhas.
- O histórico de conversas também vai para o banco (uma linha por conversa e por analista, no mesmo formato de texto). `/historico`, `/continuar`, `/hoje`, `/relatorio`, `/frequentes`, `/cliente` e `/procurar` funcionam como antes; os links do histórico abrem uma cópia só para leitura em `data\\cache\\conversas`. A retenção em dias apaga do banco as conversas antigas. A versão vista (aviso de novidades) também fica no banco.
- Se o banco cair no meio do uso, o SupAux grava em arquivo e segue; o que ficou em arquivo entra no banco na próxima abertura. Depois de uma queda ele espera alguns segundos antes de tentar de novo, para a janela não travar.
- Se o banco estiver fora do ar na abertura, o SupAux avisa e segue com os arquivos, sem travar o atendimento.
- Documentos da base de conhecimento, modelos de resposta, roteiros, consultas `.sql`, gravações de tela e planilhas continuam sendo arquivos.

## 0.71.0
- Meta de tempo por atendimento (Configurações → Geral, por exemplo 20 min). O `/relatorio`, do mês ou da semana, mostra quantos atendimentos ficaram dentro dela, por exemplo "14 de 20 (70%) em até 20 min". Sem meta definida, a linha não aparece.
- `/historico` aceita um período no fim: `hoje`, `ontem`, `semana`, `mês` ou `desde 01/10`, sozinho (`/historico semana`) ou com um termo (`/historico padaria sol semana`). O tempo total e o resumo de contato contam só esse período.
- `/etiqueta urgente nf-e` marca a conversa atual com etiquetas, e `/etiqueta remover urgente` tira uma delas. O `/relatorio`, do mês ou da semana, mostra quantas conversas e quanto tempo teve cada etiqueta, e a planilha ganha a coluna "Etiquetas". As etiquetas ficam no histórico da conversa.
- `/cliente <nome>` e `/historico <termo>` mostram o resumo de contato: quantas conversas houve, a data da primeira e a do último contato, com há quantos dias ("há 6 dias", "ontem", "hoje").
- Lembretes recorrentes: `/lembrar toda segunda 9:00 enviar o relatório`, `/lembrar todo dia 8:30 conferir a fila`, `/lembrar dias úteis 18:00 fechar os chamados`. Também vale para outros dias da semana (`toda sexta`, `todo sábado`…).
- Ao tocar, o lembrete volta para a lista com a próxima data. Se o SupAux ficou dias fechado, ele avisa uma vez só. `/lembretes` mostra a repetição, e `/lembretes cancelar <nº>` encerra.

## 0.70.0
- `/relatorio semana enviar gestor@empresa.com` manda o relatório por e-mail: o texto vai no corpo e a planilha com um atendimento por linha vai anexada, passando pela confirmação de envio de sempre. Funciona com o mês também (`/relatorio anterior enviar ...`, ou `csv` no lugar de xlsx). Sem destinatário, usa o padrão das configurações.

## 0.69.0
- O `/relatorio`, do mês ou da semana, mostra os horários de mais movimento (as 3 horas em que mais começam atendimentos, por exemplo "9h–10h (5)") e os atendimentos por dia da semana, com o dia mais cheio em destaque. Ajuda a montar a escala da equipe.

## 0.68.0
- O `/relatorio`, do mês ou da semana, compara com o período anterior: atendimentos, tempo médio e avaliações positivas, com ▲/▼ e a diferença. Exemplo: "atendimentos 12 (▲ 3) · tempo médio 14 min (▼ 2 min) · avaliações positivas 80% (▲ 5 pp)". Quando o período anterior está vazio, a comparação não aparece.

## 0.67.0
- `/relatorio semana`: o relatório dos últimos 7 dias (atendimentos, tempo, clientes, avaliações, comandos e consultas), bom para a reunião semanal. `/relatorio semana anterior` mostra os 7 dias antes desses, e `/relatorio semana xlsx` salva a planilha. O uso da IA fica de fora, porque é contado por mês.

## 0.66.0
- O `/relatorio` mostra os clientes com mais tempo de atendimento no mês. São os clientes das suas notas (`/nota`) citados pelo atendente na conversa: um nome que aparece só na resposta da IA não conta. Vale o nome mais específico ("Padaria Sol Filial" antes de "Padaria Sol").
- A planilha do `/relatorio [mês] xlsx` ganha a coluna "Cliente".

## 0.65.0
- `/historico` mostra a duração de cada conversa.
- `/cliente <nome>` e `/historico <termo>` mostram também o tempo total de atendimento com aquele cliente ou assunto, somando todas as conversas encontradas, mesmo as que não cabem na lista. Pausas de mais de 30 minutos não contam.

## 0.64.0
- `/relatorio [mês] xlsx` (ou `csv`) salva o relatório do mês em planilha, com um atendimento por linha: data, início, minutos, número de perguntas, 👍/👎, primeira pergunta e o arquivo da conversa. Exemplo: `/relatorio anterior xlsx`.
- O relatório em texto passa a lembrar como gerar a planilha.

## 0.63.0
- Tempo de atendimento no `/relatorio` (total do mês, média, mediana e o atendimento mais longo) e no `/hoje`.
- O tempo é medido pelos horários das mensagens de cada conversa. Pausas de mais de 30 minutos não contam, então um chat esquecido aberto não vira horas de atendimento.

## 0.62.0
- Quem instalou pelo código-fonte passa a ser avisado ao abrir o SupAux quando sai versão nova no GitHub, com a orientação de dar duplo clique no `atualizar.bat`. A consulta é feita uma vez por dia e, sem internet, não aparece aviso nenhum.
- Dá para desligar em Configurações → Geral → "Avisar quando houver versão nova no GitHub".

## 0.61.0
- `atualizar.bat`: atualiza com um duplo clique a instalação feita pelo código-fonte. O SupAux aberto é fechado sozinho, a versão nova é baixada do GitHub (ou de um ZIP com `--zip`), a atual fica guardada em `data\atualizacoes\fonte-anterior-*` e as dependências são atualizadas.
- Nada de pasta `SupAux-main` sobrando: o ZIP do GitHub é encaixado no lugar certo. `.env`, `.venv` e os seus dados em `data\` nunca são tocados; dos exemplos, só entram os que ainda não existem.
- Se já estiver na versão mais nova, não faz nada (`--forcar` reinstala). Em pasta com git, orienta a usar `git pull`.

## 0.60.0
- `/relatorio-base [mês]`: relatório mensal da base de conhecimento. Mostra os documentos que mais entraram nas respostas, com os 👍/👎 delas, e alerta para os que têm mais 👎 que 👍. Mostra também os documentos que nunca foram usados, as perguntas para as quais a base não tinha nada e as lacunas abertas.
- `/relatorio-base [mês] xlsx` (ou `csv`) salva a planilha com uma linha por documento.
- O SupAux passa a registrar quais documentos entram em cada resposta, com ou sem IA, em `data/uso_base.jsonl`. O registro fica só neste computador e segue a retenção do histórico.

## 0.59.0
- Painel do fornecedor no site (`/admin/`, com o token de administrador): licenças ativas, vencidas e suspensas, vagas em uso, vendas por mês, total e ticket médio, testes grátis convertidos em clientes, licenças que vencem em 30 dias e versões do SupAux em uso.
- Os números também saem por `GET /admin/resumo`, para planilha ou automação.

## 0.58.0
- Atualização automática: o fornecedor publica a versão nova no servidor de licenças (`python -m servidor_licencas publicar SupAux-X.Y.Z-windows.zip`), com um anúncio assinado pela mesma chave das licenças.
- O SupAux avisa ao abrir (uma consulta por dia, sem incomodar se estiver sem rede). `/atualizar` baixa a versão e confere a assinatura e o SHA-256: anúncio falso ou arquivo trocado são recusados.
- **Instalar atualização e reiniciar** (menu da bandeja) fecha o SupAux, guarda a versão atual, copia a nova sem tocar em `data\` nem no `.env` e abre o programa de novo. Se algo falhar na cópia, volta a versão anterior. Tudo fica registrado em `data\atualizacoes\instalacao.log`.

## 0.57.0
- Gravar só uma janela: no botão direito do ⏺ ou no menu da bandeja, escolha a janela (o sistema do cliente, por exemplo) e só ela vai para o vídeo. O resto da área de trabalho (e-mail, outras conversas) fica de fora.
- Se a janela gravada for fechada, a gravação para e o que foi gravado até ali é salvo, com aviso na mensagem. Onde o sistema não oferece esse recurso, o SupAux avisa e sugere gravar a tela inteira.
- Atalho global para pausar e continuar a gravação: **Ctrl+Alt+P** (Configurações → Geral). Ele só existe enquanto grava, para não brigar com atalhos de outros programas.

## 0.56.0
- `/gravacoes` lista as gravações da tela, as mais recentes primeiro, com duração e tamanho (lidos do próprio arquivo).
- `/gravacoes enviar <nº> <e-mail> [| assunto]` manda o vídeo por e-mail como anexo, passando pela confirmação de sempre, que agora mostra o anexo e o tamanho. O assunto padrão traz a data e a hora da gravação. Limite de 20 MB por anexo, com orientação quando passar disso.
- `/gravacoes apagar <nº>` apaga uma gravação. A mensagem de gravação salva já ensina o comando de envio.

## 0.55.0
- Pausar gravação: enquanto grava a tela aparece o botão ⏸ ao lado do ⏹ (e **Pausar gravação** no menu da bandeja). Use antes de digitar uma senha ou abrir uma tela com dados de cliente; ▶ / **Continuar gravação** volta a gravar no mesmo vídeo, e o trecho pausado fica de fora.
- O tempo pausado não conta no limite de 10 minutos. O botão mostra ⏸ ao lado do tempo, o ícone da bandeja avisa "Gravação pausada", e dá para parar direto da pausa.
- A mensagem da gravação salva informa quantas pausas houve.

## 0.54.0
- Gravar a tela: o botão ⏺ ao lado do 📷 (ou **Gravar a tela** no menu da bandeja) grava em vídeo MP4 a tela onde está o mouse, para mostrar um erro ou um passo a passo. O botão mostra o tempo (⏹ m:ss) e para com um clique; a gravação para sozinha em 10 minutos.
- O vídeo fica em `data/gravacoes/` (menu **Abrir pasta → Gravações da tela**), e o chat traz o link do arquivo, a duração e o tamanho (uns 5 MB por minuto). Nada sai do computador.
- As gravações seguem a mesma retenção do histórico de conversas. Ao sair do SupAux no meio de uma gravação, o vídeo é fechado direito antes de encerrar.
- O autoteste do `.exe` confere se o codificador de vídeo foi empacotado.

## 0.53.0
- Servidor de licenças, correção importante: atrás do Caddy o servidor enxergava o endereço do proxy como se fosse o do cliente, e os limites por endereço (10 testes por dia, 5 tentativas de entrada) viravam limites **globais**: dez pedidos de qualquer pessoa bloqueavam os testes de todos. Agora o endereço real do cliente é usado (`LICENCAS_PROXY_CONFIAVEL`, já configurado no Compose).
- Duas pessoas novas pedindo ao mesmo tempo, com uma só vaga sobrando, não passam mais as duas: a conferência da vaga e o registro da ativação são uma operação única.
- Os contadores em memória (testes por endereço, tentativas de entrada) descartam o que venceu, em vez de crescer sem limite.

## 0.52.0
- Termos de uso e Política de privacidade no site (`/termos/` e `/privacidade/`, com link no rodapé): um modelo editável em `docs/legal/`, escrito a partir do que o sistema realmente coleta e faz (licença, teste grátis, pagamento pelo Mercado Pago, painel do cliente). As decisões que cabem à empresa e ao advogado vêm marcadas com `[DEFINIR: …]`.
- O verificador de vendas passa a **reprovar** enquanto houver marca `[DEFINIR]`, o aviso de modelo ou a identificação da empresa (razão social, CNPJ, encarregado em `site/config.js`) por preencher, ou se o site estiver desatualizado em relação aos textos.
- Testes ligam o texto jurídico ao código (sessão de 2 horas, janela de 30 dias, teste de 14 dias, tolerância de 15 dias), para o texto não ficar diferente do que o sistema faz.

## 0.51.0
- Base de conhecimento viva: `/lacunas` junta as perguntas parecidas que receberam 👎 três vezes ou mais (em ocasiões diferentes, sem uma boa resposta depois) e mostra o que falta na base.
- `/lacunas criar <nº> [título]` monta um rascunho de documento (problema, variações da pergunta e as respostas que falharam) em `data/lacunas`, fora da busca, para você completar e mover para a base. `/lacunas ignorar <nº>` encerra o caso.
- A semelhança entre as perguntas usa o glossário da base: com `nf = nota fiscal = nfe`, “NF travada” e “nota fiscal travada” contam como o mesmo problema.
- O SupAux avisa ao abrir quando surge uma lacuna nova (sem repetir o aviso). Uma 👍 posterior para a mesma pergunta encerra a lacuna sozinha.

## 0.50.1
- Corrigido o autoteste do `.exe` nos builds comerciais com servidor de licenças: sem licença, o próprio bloqueio de licença barrava o `/sql` que o teste usa, e o build ficaria vermelho sem publicar nada. Agora o autoteste confere o bloqueio de escrita no banco direto no comando, sem passar pela licença (e sem liberar nada).
- Testes cobrem o autoteste nos três tipos de build: livre, comercial sem servidor e comercial com servidor.

## 0.50.0
- Backup do banco de licenças: `python -m servidor_licencas backup [pasta] [--manter N]` gera uma cópia consistente com o servidor no ar, confere a integridade antes de valer e apaga as mais antigas.
- Restauração: `python -m servidor_licencas restaurar <arquivo> [--forcar]` recusa arquivo que não seja um backup íntegro e, ao substituir um banco existente, guarda o atual antes.
- O `docker-compose.yml` ganhou o serviço `backup` (uma cópia por dia, 30 guardadas) e o CI confere o backup dentro do container.

## 0.49.0
- Teste grátis emitido pelo servidor de licenças: `/licenca teste [e-mail]` libera 14 dias, com licença assinada, uma vez por computador; pedir de novo não prorroga. O teste não tem tolerância depois do prazo e avisa 3 dias antes.
- Com servidor de licenças configurado, o teste local (que dava para reiniciar apagando um arquivo) deixa de existir: sem licença o SupAux mostra como pedir o teste ou ativar a chave.
- O servidor limita 10 testes novos por endereço por dia e lista os testes em `GET /admin/testes`.

## 0.48.1
- A imagem Docker do servidor de licenças agora é construída e testada a cada mudança: o CI sobe o container, confere a saúde, o site, a administração, a emissão da licença assinada, que o container não roda como root e que o banco sobrevive a um reinício.

## 0.48.0
- Kit para colocar o servidor no ar: `Dockerfile` enxuto (sem Qt nem LangChain), `docker-compose.yml` com HTTPS automático (Caddy), `Caddyfile` e `.env.exemplo`.
- `scripts/verificar_venda.py`: confere se está tudo pronto para vender (chave privada × pública do build, token de administrador, Mercado Pago, endereço público, preços de exemplo, site) e, com `--servidor`, testa o servidor no ar. Reprova com código 1 se houver falha.
- Guia `docs/COLOCAR_A_VENDA.md`: a ordem completa, do par de chaves ao ensaio com pagamento de teste.

## 0.47.0
- Site do SupAux (pasta `site/`): apresentação, recursos, uso em equipe, segurança, planos com contratação online, instalação e o manual. Servido pelo mesmo servidor de licenças.
- Painel do cliente (`/conta/`): entra com a chave da licença e o e-mail da compra; mostra a situação, a validade, os analistas usando e os pagamentos; permite renovar e pagar pelo Mercado Pago e baixar o arquivo da licença para ativar sem internet ou colocar na pasta da equipe.
- Segurança do painel: sessão assinada de 2 horas, bloqueio de 15 minutos depois de 5 tentativas erradas, resposta igual para chave ou e-mail errados e textos do servidor sempre mostrados como texto puro.
- `scripts/gerar_site.py` gera as páginas; os testes avisam se o site ficar desatualizado.

## 0.46.0
- Pagamento da licença pelo Mercado Pago (Pix, boleto e cartão): o servidor de licenças cria o link de pagamento, recebe o aviso (webhook assinado), confere o pagamento direto na API do Mercado Pago (aprovado, em reais e com o valor do pedido) e só então cria ou renova a licença.
- `/licenca renovar [mensal|anual]` mostra o valor e o link de pagamento; `/licenca atualizar` traz a licença nova assim que o pagamento é confirmado (ou o SupAux renova sozinho ao abrir).
- Renovação soma o período ao que ainda resta; estorno ou contestação suspende a licença; aviso repetido não duplica; se o Mercado Pago falhar, ele tenta de novo.
- Preços definidos pelo fornecedor em um arquivo (`precos.exemplo.json`), por analista e por período.

## 0.45.0
- Ativação por chave: `/licenca ativar SUPX-XXXX-XXXX-XXXX` pede a licença assinada ao servidor de licenças do fornecedor, confere a assinatura e grava no computador.
- Renovação automática: ao abrir, o SupAux renova a licença sozinho quando faltam 45 dias ou menos para vencer (uma tentativa por dia). Sem internet, nada muda.
- Novo servidor de licenças (`servidor_licencas/`, para o fornecedor): cria, renova, suspende e muda as vagas das licenças; conta as vagas por analista (quem usou nos últimos 30 dias), entrega a licença assinada e recusa o excedente. É o que o pagamento vai acionar na próxima fase.
- O endereço do servidor vai no build comercial (variável `SUPAUX_LICENSE_SERVER` do GitHub) ou no `.env` (`SUPAUX_SERVIDOR_LICENCAS`).

## 0.44.0
- Controle de licença: o SupAux passa a conferir um arquivo de licença assinado (cliente, plano, vagas e validade), sem precisar de internet. A versão livre continua sem exigir nada; o build comercial embute a chave pública do fornecedor.
- `/licenca` mostra a situação (validade, analistas em uso × contratados) e `/licenca ativar <arquivo>` ativa uma licença. A TI pode deixar `licenca.json` na pasta da equipe para cobrir todos.
- Sem licença há 14 dias de teste. Aviso 15 dias antes de vencer e 15 dias de tolerância depois; então banco, IA e equipe são bloqueados, mas manual, busca, notas e histórico seguem liberados.
- Vagas: cada analista registra o uso em `licencas\` na pasta da equipe; passar do contratado só avisa.
- Ferramenta do fornecedor `scripts/emitir_licenca.py` (gera as chaves e emite licenças). A chave privada nunca entra no repositório.
- O autoteste do `.exe` confere também a assinatura de licenças.

## 0.43.0
- Executável pelo GitHub: a rotina "Gerar executável (Windows)" monta o `SupAux.exe` num Windows do GitHub, abre o programa por dentro para conferir que tudo funciona e deixa o `.zip` para baixar (ou anexa à Release quando você cria uma versão).
- Correção no pacote do `.exe`: o `/sql` e o `/explicar-sql` precisam dos módulos do `sqlglot` e do driver do PostgreSQL, que agora entram no pacote.
- Novo `SupAux.exe --selftest arquivo.txt`: testa o programa por dentro e grava o resultado (usado pela rotina do GitHub).

## 0.42.0
- Manual do usuário atualizado: 15 capítulos, agora com "Base de conhecimento e busca" e "Trabalhando em equipe" (passar atendimento, caixa de entrada, painel do gestor, retenção), e todos os comandos da `/ajuda` explicados.
- Telas refeitas com a versão atual, incluindo a nova opção de retenção em Configurações → Geral, o painel da equipe e a caixa de entrada.

## 0.41.0
- Retenção dos dados da equipe (LGPD): Configurações → Geral → "Apagar dados da equipe com mais de N dias". Ao abrir, cada analista apaga da pasta da equipe só o que é seu: as consultas antigas da própria auditoria e os itens já lidos da própria caixa. Notas de clientes e arquivos de colegas não são tocados. A TI pode definir o valor na configuração padrão da empresa.
- `/equipe` passa a mostrar a retenção em vigor.
- Corrigido o texto de permissões do `LEIA-ME.txt` da pasta da equipe (inclui a pasta `caixa`).
- Testes com a pasta da equipe cheia (8 analistas, 12 mil consultas, 200 clientes) garantem que o painel e as notas continuam rápidos.

## 0.40.0
- `/passar <analista> [recado]`: passa o atendimento para um colega, com o resumo da conversa e o seu recado. A pessoa é avisada ao abrir o SupAux (e com o SupAux aberto, em até 1 minuto).
- `/lembrar-para <analista> <quando> <texto>`: cria um lembrete que toca no computador do colega, no horário combinado (ex.: `/lembrar-para maria 15h retornar ao cliente Silva`).
- `/recebidos [nº|limpar]`: lista o que os colegas enviaram; abrir um item o marca como lido.
- Tudo pela pasta da equipe (`caixa\<analista>\`), cada envio num arquivo novo, sem conflito na rede.

## 0.39.0
- `/painel-equipe [hoje|semana|mes|N dias]`: painel do gestor com o que a equipe fez no período: consultas ao banco por analista (inclusive as da IA, erros e tempo médio), consultas por banco, as mais lentas, erros recentes, notas de clientes por analista e os clientes com mais notas. Usa só a pasta da equipe; `/exportar` leva a tabela por analista ao Excel.

## 0.38.0
- Instalação padronizada: `instalar.bat /equipe \\servidor\SupAux` já deixa o computador ligado à pasta da equipe.
- Configuração padrão da empresa: a TI exporta as configurações para a pasta da equipe e todos os SupAux aplicam ao abrir, inclusive quando ela muda. Tema, atalhos e fonte de cada um não são alterados.
- `/equipe`: mostra o analista, a pasta da equipe, o que está compartilhado e se a configuração padrão foi aplicada.
- Aviso de versão nova também com o SupAux aberto (conferido a cada 4 horas).
- Guia de implantação para a TI em `docs/IMPLANTACAO.md`.

## 0.37.0
- Uso em equipe pela pasta compartilhada: `/nota` passa a ser vista por todos, e `/cliente` mostra as notas da equipe com o nome de quem anotou.
- Auditoria central: as consultas ao banco (inclusive as da IA) ficam registradas na pasta da equipe. `/consultas-executadas equipe` mostra o que cada analista consultou.
- Aviso de versão nova: quando a TI publica uma versão mais recente na pasta da equipe (`versao.txt`), o SupAux avisa ao abrir.

## 0.36.0
- Manual do usuário com as telas do SupAux, explicado passo a passo: primeiros passos, perguntas, comandos, banco de dados, atendimento, e-mails e chamados, configurações, privacidade, atalhos e o que fazer quando algo não funciona.
- Abra pelo menu da bandeja → *Manual do usuário* ou com `/manual`. Abre no navegador, sem internet, e dá para imprimir ou salvar em PDF.

## 0.35.0
- `/consultas-executadas`: lista o que rodou no banco, inclusive o que a IA consultou sozinha, com banco, linhas, tempo e erros. `/consultas-executadas ia` filtra só as da IA; `/consultas-executadas 3` mostra o SQL completo, pronto para rodar de novo. Fica só neste computador, sem os resultados, e segue a opção "salvar histórico".
- Pergunte à IA "em que tabela fica o cliente 123?": ela usa o `/onde-esta` sozinha.

## 0.34.0
- `/onde-esta <valor>`: descobre em quais tabelas e colunas do banco aparece um valor, como o código de um cliente, o número de um pedido ou um e-mail. A resposta já traz o `/sql` pronto para ver as linhas.
- Feito para não pesar no banco: só leitura, uma passada por tabela, tabelas muito grandes ficam de fora (e são listadas) e o tempo total é limitado. `schema=nome` restringe a busca.

## 0.33.0
- `/saude-banco [perfil]`: check-up do PostgreSQL agora. Mostra conexões perto do limite, consultas rodando há mais de 5 min, sessões travadas esperando outra (e quem está travando), transações esquecidas abertas, cache, deadlocks e tamanho do banco. Só lê as estatísticas: encerrar sessões continua com o DBA.
- Quando você disser que "o sistema está lento" ou "travando", a IA faz esse check-up sozinha antes de responder.

## 0.32.0
- `/comparar Produção Homologação SELECT …` roda a mesma consulta nos dois bancos e mostra só as diferenças: linhas que existem de um lado só e, linha a linha, as colunas que mudaram ("`valor`: 30 → 60"). Bom para o caso "em homologação funciona e em produção não".
- Também funciona com consulta salva (`/comparar Produção Homologação parametros nome=timeout`) e, com um perfil só, compara o banco ativo com ele.

## 0.31.0
- `/explicar-sql` sugere o índice quando uma tabela grande é lida inteira, por exemplo `CREATE INDEX CONCURRENTLY idx_pedidos_status ON pedidos (status);`, pronto para enviar ao DBA. O SupAux só sugere; nunca cria nada no banco.
- Pergunte à IA "por que essa consulta está lenta?" ou "o que esse SQL faz?": ela analisa o plano sozinha, sem executar a consulta (também em outro ambiente, como Homologação).

## 0.30.0
- `/explicar-sql`: explica o que uma consulta faz (tabelas, junções, filtros, ordem, limite) e mostra o plano do banco, com alertas como "leitura completa da tabela pedidos (~250.000 linhas): um índice nas colunas do filtro pode ajudar". Usa `EXPLAIN` sem executar a consulta.
- Funciona com SQL digitado, com consulta salva (`/explicar-sql bloqueados login=maria`) ou, sem nada, com o último `/sql`. Com IA, vem também uma explicação em palavras simples.
- Botão 🔍 Explicar abaixo dos resultados de `/sql` e `/rodar`.

## 0.29.0
- `/salvar-conversa`: salva a conversa em `data/exportacoes/` como página HTML (abre no navegador, com tabelas e código formatados) ou `/salvar-conversa md`, para anexar ao chamado ou e-mail.
- Ctrl+S (⤓) também exporta em HTML, além de Markdown.
- `/resumo` (e o chamado e o e-mail de resumo) mostra a duração do atendimento: "25 min (10:02 → 10:27)".

## 0.28.0
- Tema "Automático (segue o Windows)": troca entre claro e escuro junto com o sistema, inclusive com o SupAux aberto.
- ↑/↓ no campo lembra as mensagens anteriores mesmo depois de fechar o SupAux (se o histórico estiver ligado).
- Clique direito num resultado em tabela → "Copiar tabela (para o Excel)": cada coluna cai na sua célula.

## 0.27.0
- Exemplos prontos de chamado em `data/exemplos_chamado/` (Jira e integradores como Power Automate/n8n), com instruções.
- Autenticação do sistema de chamados por cabeçalho completo (`TICKET_AUTH`, ex.: Basic do Jira), além do `TICKET_TOKEN`.
- A IA abre chamado quando você pedir ("abre um chamado disso"), sempre com a janela de confirmação.
- `/para-cliente en …` / `es …`: reescreve para o cliente em inglês ou espanhol.

## 0.26.0
- `/chamado [título]`: monta o chamado com o resumo do atendimento e o cliente reconhecido; envia ao sistema de chamados (GLPI, Jira, Zendesk, Power Automate, n8n…) depois da sua confirmação, ou entrega o texto pronto para copiar.
- Configurações → E-mail / Chamados: endereço do sistema de chamados (token opcional no `.env`).

## 0.25.0
- Atalhos de comando: `/atalho sl = /rodar sessoes_lentas minutos=5` e depois é só digitar `/sl` (também da pasta da equipe, em `atalhos.txt`).
- Comando digitado errado sugere o certo: "Você quis dizer `/rodar`?".
- Organização interna dos comandos (mais fácil de manter e de testar).

## 0.24.0
- "Relatar problema do SupAux…" no menu da bandeja: gera um .zip com log, testes do ambiente e configurações para enviar ao responsável (sem senhas, conversas ou dados pessoais).
- Cliente com notas citado na pergunta: a resposta ganha o botão "📝 Notas: <cliente>".

## 0.23.0
- IA em servidor compatível com a OpenAI (Ollama, LM Studio, Azure, gateway da empresa): os dados não precisam sair da rede e não há custo por token. Configurações → IA / RAG → Provedor.
- Botão "Listar modelos…" pergunta ao servidor quais modelos estão disponíveis.
- `/diagnostico` e "Testar IA" mostram qual servidor está em uso.

## 0.22.0
- 🙈 Ocultar dados pessoais na tela (menu da bandeja ou Ctrl+Shift+O), para compartilhar a tela com o cliente.
- Ações rápidas abaixo das respostas: 📄 Exportar e 💾 Salvar consulta depois de um resultado; ✉ Para o cliente depois de uma resposta.
- O chat não pula mais para o fim enquanto você lê mensagens anteriores: aparece o botão "↓ Novas mensagens".

## 0.21.0
- `/ajuda` organizada por temas: `/ajuda banco`, `/ajuda atendimento`, `/ajuda tudo`; F1 abre a ajuda.
- Depois de atualizar, o chat mostra uma vez o que mudou; `/novidades` mostra de novo.

## 0.20.0
- `/importar-url` traz páginas da wiki interna ou de fornecedores para a base; `/atualizar-web` baixa de novo.
- Clique direito numa resposta: **Copiar código** (só o SQL/comando) e **Enviar por e-mail…**.

## 0.19.0
- `/continuar` retoma uma conversa anterior, com o contexto para a IA.
- 📷 Capturar uma área da tela e anexar ao chat (botão ao lado do campo ou menu da bandeja).
- Retenção do histórico (LGPD): apaga conversas com mais de N dias (Configurações → Geral).

## 0.18.0
- Autocompletar: digite `/` para ver os comandos; depois de `/rodar `, `/modelo `… aparecem os nomes. Tab completa.
- `/procurar` busca em tudo: base, conversas, notas, consultas, modelos e roteiros.
- `/diagnostico` testa IA, banco, e-mail, pastas e disco.

## 0.17.0
- Arraste um `.log` para o chat (ou `/log`): erros agrupados e diagnóstico.
- Roteiros de diagnóstico da equipe (`/roteiros`, `/roteiro`).
- Ctrl+F localiza texto na conversa.

## 0.16.0
- Glossário de sinônimos na busca (NF = nota fiscal): `/glossario`, `/sinonimo`.
- `/frequentes`: perguntas que mais se repetem.
- 📌 Fixar o chat sempre por cima das outras janelas.

## 0.15.0
- "Reescrever para o cliente" (clique direito numa resposta ou `/para-cliente`).
- `/hoje`: painel do dia.
- Backup dos dados em .zip pelo menu da bandeja.

## 0.14.0
- Base de conhecimento da equipe (`<pasta da equipe>/base`).
- Notas por cliente (`/nota`, `/cliente`).
- "Não perturbe" no menu da bandeja.

## 0.13.0
- Monitores de consultas (`/monitorar bloqueios 5m`).
- `/relatorio` do mês.
- Exportar/importar configurações da equipe.

## 0.12.0
- Salvar resposta na base de conhecimento (clique direito).
- `/salvar-consulta` a partir do último `/sql`.
- Atalho global Ctrl+Alt+Space para perguntar sobre o texto copiado.

## 0.11.0
- `/exportar` resultados para Excel/CSV.
- Lembretes (`/lembrar 30m …`).
- "Perguntar sobre o texto copiado" no menu da bandeja.

## 0.10.0
- Base lê páginas HTML, e-mails `.eml` e planilhas `.xlsx`.
- Pasta compartilhada da equipe para consultas e modelos.
- Ícone da bandeja com status (verde = online, amarelo = offline).
