# Servidor de licenças do SupAux (para o fornecedor)

Guarda as licenças vendidas, conta as vagas por **analista** e entrega a cada SupAux a licença
**assinada** (a mesma verificada offline por `core/license.py`). Não vai no pacote do cliente.

## Subir

**Em produção:** use o kit com Docker e HTTPS automático (`docker-compose.yml`, `Caddyfile`, `.env.exemplo`) e siga `docs/COLOCAR_A_VENDA.md`; `python scripts/verificar_venda.py --servidor https://…` confere tudo. O que segue é o jeito manual (testes locais):

```
pip install -r servidor_licencas/requirements.txt
python scripts/emitir_licenca.py chaves --saida chaves        # uma vez
set LICENCAS_ARQUIVO_CHAVE_PRIVADA=chaves.privada.txt         # ou LICENCAS_CHAVE_PRIVADA=<texto>
set LICENCAS_TOKEN_ADMIN=<um segredo longo>
set LICENCAS_BANCO=licencas.db                                # padrão: licencas.db
set LICENCAS_HOST=0.0.0.0  &  set LICENCAS_PORTA=8080         # padrão: 127.0.0.1:8080
python -m servidor_licencas
```

Coloque-o atrás de HTTPS (proxy reverso: Caddy, nginx, o próprio provedor). **Nunca exponha em
HTTP puro**: a chave de licença trafega nas requisições. Faça backup do arquivo `licencas.db`.

## Fornecedor (administração)

Todas as chamadas levam `Authorization: Bearer <LICENCAS_TOKEN_ADMIN>`:

| Chamada | O que faz |
|---|---|
| `POST /admin/licencas` `{cliente, plano, vagas, validade, email}` | cria a licença e devolve a chave `SUPX-XXXX-XXXX-XXXX` |
| `GET /admin/licencas` | lista todas |
| `GET /admin/licencas/{chave}` | detalhe, analistas ativos (30 dias) e ativações |
| `POST /admin/licencas/{chave}/renovar` `{validade}` | estende a validade (reativa a suspensa) |
| `POST /admin/licencas/{chave}/suspender` / `reativar` | bloqueia / libera a chave |
| `POST /admin/licencas/{chave}/vagas` `{vagas}` | muda o número de analistas |

Exemplo:

```
curl -X POST https://licencas.exemplo.com.br/admin/licencas -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"cliente":"Empresa X","plano":"equipe","vagas":10,"validade":"2027-06-30"}'
```

É exatamente isto que o gateway de pagamento vai chamar quando um pagamento for confirmado
(criar a licença na compra, renovar na cobrança seguinte, suspender na inadimplência).

## Pagamento pelo Mercado Pago (Checkout Pro: Pix, boleto e cartão)

Sem estas variáveis o servidor sobe normalmente, só que **sem vendas** (as rotas de pedido devolvem 503).

```
set MERCADOPAGO_ACCESS_TOKEN=<Access Token da sua aplicação no Mercado Pago>
set MERCADOPAGO_WEBHOOK_SECRET=<assinatura secreta do webhook, no painel do Mercado Pago>
set LICENCAS_URL_PUBLICA=https://licencas.exemplo.com.br      # endereço HTTPS deste servidor
set LICENCAS_ARQUIVO_PRECOS=precos.json                        # copie de precos.exemplo.json
set LICENCAS_URL_SITE=https://exemplo.com.br/pagamento         # opcional: para onde o cliente volta
```

1. **Preços:** copie `precos.exemplo.json` para `precos.json` e ponha os **seus** valores (em reais,
   por analista e por período). Os valores do exemplo são só para teste.
2. **No painel do Mercado Pago** (Suas integrações → sua aplicação → Webhooks): cadastre
   `https://licencas.exemplo.com.br/webhooks/mercadopago`, marque o evento **Pagamentos** e copie a
   assinatura secreta para `MERCADOPAGO_WEBHOOK_SECRET`.
3. **Teste primeiro com as credenciais de teste** do Mercado Pago (usuários e cartões de teste), antes
   de trocar para as de produção.

| Chamada (pública) | O que faz |
|---|---|
| `GET /v1/planos` | planos e preços (por analista, por período) |
| `POST /v1/pedidos` `{cliente, email, plano, vagas, periodo}` | cria o pedido e devolve `{pedido, valor, link}` (link do Mercado Pago) |
| `POST /v1/pedidos/renovar` `{chave, periodo, vagas?}` | pedido de renovação de uma licença existente |
| `GET /v1/pedidos/{pedido}` | situação; quando pago, devolve a `chave` e a `validade` |
| `POST /webhooks/mercadopago` | aviso do Mercado Pago (assinatura obrigatória) |
| `GET /admin/pedidos` | todos os pedidos (token de administrador) |

Como o pagamento vira licença:

- O webhook só diz "olhe o pagamento N". O servidor **consulta o pagamento na API do Mercado Pago**
  com o seu token e só libera se estiver *approved*, em BRL e com o **mesmo valor** do pedido.
  Webhook sem assinatura válida é recusado (401).
- Compra nova: cria a licença (chave `SUPX-…`) com validade de 1 mês ou 1 ano a partir do pagamento.
- Renovação: soma o período ao que **ainda resta** da licença (não perde dias já pagos); se estiver
  vencida, conta a partir de hoje. Reativa uma licença suspensa. Pode mudar o número de vagas.
- Pagamento repetido ou aviso duplicado não cria outra licença.
- Estorno ou contestação (*refunded*, *charged_back*, *cancelled*) do pagamento que liberou a licença
  **suspende** a licença e marca o pedido como reembolsado.
- Se o Mercado Pago estiver fora do ar na hora do aviso, o servidor responde erro e o Mercado Pago
  tenta de novo mais tarde.

No SupAux, o cliente usa `/licenca renovar [mensal|anual]` (mostra o valor e o link de pagamento) e,
depois de pagar, `/licenca atualizar` (ou espera: ao abrir, o SupAux renova sozinho).

**Limites:** cada pagamento vale um período (não há cobrança automática recorrente: o cliente
renova pagando de novo). A nota fiscal e os termos de uso são com você. O Mercado Pago não foi testado
aqui contra a API real, só contra uma simulação das chamadas usadas; faça um pagamento de teste no
ambiente de testes do Mercado Pago antes de vender.

## Atrás de um proxy (Caddy, nginx): o endereço do cliente

Os limites por endereço (10 testes novos por dia, 5 tentativas erradas de entrada) precisam do endereço **do cliente**.
Atrás de um proxy, o servidor só vê o do proxy, e o do cliente chega no cabeçalho `X-Forwarded-For`. Esse cabeçalho só é
aceito de proxies confiáveis, definidos em `LICENCAS_PROXY_CONFIAVEL` (padrão `127.0.0.1`):

- **Docker Compose:** já vem com `LICENCAS_PROXY_CONFIAVEL=*`, o que é seguro **porque a porta 8080 não é publicada**: só o Caddy
  alcança o servidor. Se você publicar a 8080 (`ports:`), apague essa variável, senão qualquer um falsifica o cabeçalho e
  escapa dos limites.
- **Sem a variável atrás de um proxy**, os limites viram **globais**: dez pedidos de qualquer pessoa bloqueiam os testes de todo mundo
  pelo resto do dia. Foi um defeito da primeira versão do kit, corrigido na 0.53.0.
- Fora de proxy (rodando direto), não defina nada.

## Backup e restauração

O banco `licencas.db` é o que prova quem pagou: perdê-lo é perder as licenças vendidas.

```
python -m servidor_licencas backup                 # copia para backups/ ao lado do banco
python -m servidor_licencas backup /mnt/nuvem --manter 30
python -m servidor_licencas restaurar backups/licencas-20261003-090000.db            # banco novo/vazio
python -m servidor_licencas restaurar backups/licencas-20261003-090000.db --forcar   # substitui o atual
```

- O backup é uma cópia **consistente com o servidor no ar** (não precisa parar nada), conferida antes de valer,
  e as mais antigas além de `--manter` (padrão 14) são apagadas. Não usa a chave privada.
- Com Docker, o `docker-compose.yml` já traz o serviço `backup`: uma cópia por dia em `dados/backups`
  (30 guardadas). Manual: `docker compose exec servidor python -m servidor_licencas backup /dados/backups`.
- **Isso não protege de perder a máquina:** as cópias ficam no mesmo disco. Leve `backups/` para fora da máquina
  (`scp`, `rclone` para um armazenamento na nuvem, snapshot do provedor) e guarde também a chave privada, em
  outro lugar. Com a chave pública no build e a privada guardada, um banco restaurado volta a valer.
- Restaurar: **pare o servidor**, rode `restaurar … --forcar` (o banco atual fica guardado ao lado, com
  `.antes-da-restauracao-…`) e suba de novo. Um arquivo que não seja um backup íntegro do banco é recusado sem
  alterar nada.

## Teste grátis (emitido pelo servidor)

`POST /v1/teste` `{maquina, analista, computador, email?, versao?}` devolve uma licença **assinada** do plano
`teste` (1 vaga, 14 dias) e grava o computador: pedir de novo devolve o mesmo teste, **sem prorrogar**; depois
do prazo responde 402. Cada endereço pode abrir até 10 testes novos por dia (429 depois disso). O e-mail é
opcional e fica em `GET /admin/testes` (token de administrador), útil para falar com quem experimentou: informe
isso na sua política de privacidade.

No SupAux, quando há servidor de licenças configurado, **não existe mais teste local**: sem licença o app fica
bloqueado e mostra como pedir o teste, com `/licenca teste [e-mail]` (precisa de internet uma vez). O teste não tem
tolerância depois do prazo e avisa 3 dias antes. Para continuar, o cliente contrata e usa `/licenca ativar SUPX-…`,
que troca o teste pela licença. Sem servidor configurado (licença só por arquivo), o teste local de 14 dias continua.

## Painel do fornecedor

A página `/admin/` do site pede o token de administrador e mostra:
- licenças ativas, vencidas e suspensas;
- vagas em uso (analistas nos últimos 30 dias, até o limite de cada licença) contra as contratadas;
- vendas dos últimos 12 meses (pedidos pagos), total e ticket médio;
- testes grátis e quantos viraram clientes. Conta como convertido o teste cujo computador passou a
  usar uma licença paga, ou cujo e-mail é o de uma licença;
- licenças que vencem nos próximos 30 dias;
- versões do SupAux em uso.

Os mesmos números saem em JSON por `GET /admin/resumo` (com `Authorization: Bearer <token>`).

## Atualização automática dos clientes

Depois de gerar o executável (rotina **Gerar executável (Windows)**, que entrega o
`SupAux-X.Y.Z-windows.zip`), publique a versão no servidor:

```bash
python -m servidor_licencas publicar SupAux-0.58.0-windows.zip --notas "Gravar só uma janela; atualização automática."
# no Docker:
docker compose run --rm -v "$PWD:/pacotes" licencas python -m servidor_licencas publicar /pacotes/SupAux-0.58.0-windows.zip
```

O comando copia o .zip para `LICENCAS_PASTA_ATUALIZACOES` (padrão: `atualizacoes/` ao lado do
banco) e grava `ultima.json`: versão, nome, tamanho e SHA-256, **assinados com a chave privada
das licenças**. Ele recusa uma versão igual ou mais antiga que a publicada (use `--forcar` para
voltar atrás de propósito).

Os SupAux com servidor configurado consultam `GET /v1/atualizacao` uma vez por dia ao abrir e
avisam no chat. `/atualizar` baixa de `GET /v1/atualizacao/<arquivo>` e confere assinatura e
SHA-256. Um manifesto sem a assinatura certa, ou um arquivo diferente do anunciado, é recusado.
Depois disso, a bandeja oferece **Instalar atualização e reiniciar**: um script do PowerShell
espera o SupAux fechar, guarda a versão anterior em `data\atualizacoes\anterior-*`, copia a
nova por cima sem tocar em `data\` nem no `.env`, e abre o programa de novo. Se a cópia
falhar, ele volta a versão anterior. O registro fica em `data\atualizacoes\instalacao.log`.

## Site e painel do cliente

O mesmo servidor serve o **site** (pasta `site/` na raiz do projeto; outra pasta com `LICENCAS_PASTA_SITE`)
e o manual (`/manual/`, vindo de `docs/manual`). Abrindo o endereço do servidor no navegador:

| Página | O que tem |
|---|---|
| `/` , `/recursos/`, `/equipe/`, `/seguranca/` | apresentação do SupAux |
| `/planos/` | planos e preços (lidos do `precos.json`), formulário de contratação e pagamento |
| `/retorno/?pedido=…` | para onde o Mercado Pago devolve o cliente: mostra a chave quando o pagamento é confirmado |
| `/conta/` | **painel do cliente**: situação, validade, analistas usando, histórico de pagamentos, **renovar e pagar**, baixar o arquivo da licença |
| `/baixar/` | instalação e link de download |

**Entrada no painel:** chave da licença + o e-mail informado na compra (sem e-mail cadastrado, a licença não
entra). A sessão dura 2 horas, e 5 tentativas erradas bloqueiam por 15 minutos. Os endereços são
`POST /portal/entrar`, `GET /portal/minha-licenca`, `POST /portal/renovar` e `GET /portal/licenca.json`
(todos com a sessão do próprio cliente; ninguém consegue olhar a licença de outro).

**Ajustes sem mexer no código:** `site/config.js` guarda o endereço do download (`downloadUrl`, por exemplo a
página de Releases se o repositório for público), o e-mail de contato (`contato`) e, se o site ficar em outro
endereço, o `apiBase`. Os textos e o menu ficam em `scripts/gerar_site.py`; depois de editar, rode
`python scripts/gerar_site.py` (os testes avisam se as páginas ficarem desatualizadas) e o visual está em
`site/style.css`.

**Limites:** entrar com chave + e-mail é um acesso simples (quem souber os dois entra); o passo seguinte
é um link de acesso enviado por e-mail, que precisa de um servidor de e-mail configurado. O site não
tem cadastro de contas nem acompanha vários contratos de uma mesma empresa num só login.

## Cliente (o SupAux)

No build comercial, o GitHub grava o servidor (variável `SUPAUX_LICENSE_SERVER`); ou, em cada
computador, no `.env`: `SUPAUX_SERVIDOR_LICENCAS=https://licencas.exemplo.com.br`.

- `/licenca ativar SUPX-XXXX-XXXX-XXXX` pede a licença ao servidor, confere a assinatura e grava.
- Ao abrir, o SupAux renova sozinho quando faltam 45 dias ou menos (uma tentativa por dia). Sem
  internet nada muda: vale a licença já gravada.
- Vagas: quem usou a chave nos últimos 30 dias ocupa uma vaga, em quantos computadores for. Passou
  do limite, o servidor recusa a ativação de outro analista (409) com a lista de quem está usando.

## Respostas do servidor a `POST /v1/licenca`

| Código | Significado |
|---|---|
| 200 | licença assinada |
| 402 | licença vencida (renove) |
| 403 | licença suspensa |
| 404 | chave desconhecida |
| 409 | todas as vagas em uso |

## Limites

- O nome do analista vem do computador e não é autenticado: a contagem de vagas depende de cada
  pessoa usar o próprio usuário (ou `SUPAUX_USUARIO`).
- O teste grátis é por computador (identificador do sistema, em hash): quem reinstala o Windows ou clona a máquina ganha outro teste. É um freio, não uma trava absoluta.
