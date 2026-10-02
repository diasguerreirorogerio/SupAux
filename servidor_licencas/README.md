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
