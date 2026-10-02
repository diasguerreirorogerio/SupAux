# Servidor de licenças do SupAux (para o fornecedor)

Guarda as licenças vendidas, conta as vagas por **analista** e entrega a cada SupAux a licença
**assinada** (a mesma verificada offline por `core/license.py`). Não vai no pacote do cliente.

## Subir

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
- O teste de 14 dias sem chave continua local (a emissão de teste pelo servidor fica para depois).
- Não há painel web do cliente ainda (fase 4): por ora o pedido sai pelo `/licenca renovar` ou pela API.
