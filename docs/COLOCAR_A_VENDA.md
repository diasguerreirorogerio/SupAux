# Colocando o SupAux à venda (passo a passo para o fornecedor)

Ordem recomendada. Cada passo diz como conferir; no fim, `scripts/verificar_venda.py` confirma tudo.

## 1. Chaves da licença (uma vez)

No seu computador, na pasta do SupAux:

```
.venv\Scripts\python scripts\emitir_licenca.py chaves --saida chaves
```

Cria `chaves.privada.txt` (**segredo**: assina as licenças; guarde num cofre/gerenciador de senhas e faça cópia) e `chaves.publica.txt`. Se perder a privada, as licenças já emitidas continuam valendo, mas você não consegue emitir novas com a mesma chave pública.

## 2. Mercado Pago

1. Em *Suas integrações*, crie uma aplicação (Checkout Pro). Copie o **Access Token** (começa com `APP_USR-`; o de teste começa com `TEST-`).
2. Em *Webhooks* da aplicação: URL `https://SEU-DOMINIO/webhooks/mercadopago`, evento **Pagamentos**; copie a **assinatura secreta**.
3. Comece pelas credenciais de **teste** (passo 7) e só depois troque pelas de produção.

## 3. Preços

Copie `servidor_licencas/precos.exemplo.json` para `servidor_licencas/precos.json` e ponha os seus valores (em reais, **por analista**, por mês/ano). Os valores do exemplo são de teste e o verificador reprova se ficarem.

## 4. Servidor na internet

Precisa de uma máquina Linux com Docker (uma VPS pequena basta) e de um domínio apontando para ela (registro A), com as portas 80 e 443 abertas.

```
git clone <este repositório> && cd SupAux/servidor_licencas
cp .env.exemplo .env          # preencha: DOMINIO, chave privada, token de administrador, Mercado Pago
cp precos.exemplo.json precos.json   # e ajuste os preços
docker compose up -d --build
```

- `LICENCAS_CHAVE_PRIVADA` = o conteúdo de `chaves.privada.txt`.
- `LICENCAS_TOKEN_ADMIN` = 24+ caracteres aleatórios (ex.: `python -c "import secrets; print(secrets.token_urlsafe(32))"`).
- O Caddy obtém o certificado HTTPS sozinho. O banco fica no volume `dados`: **faça backup**.
- Edite `site/config.js` (download e contato) antes de subir.

Conferir: abra `https://SEU-DOMINIO/` (site) e `https://SEU-DOMINIO/saude` (`{"ok":true}`).

## 5. Variáveis do GitHub (build comercial)

No repositório: *Settings → Secrets and variables → Actions → Variables*:

| Variável | Valor |
|---|---|
| `SUPAUX_LICENSE_PUBLIC_KEY` | conteúdo de `chaves.publica.txt` |
| `SUPAUX_LICENSE_SERVER` | `https://SEU-DOMINIO` |

Sem a primeira, o `.exe` sai **livre** (sem exigir licença).

## 6. Conferir tudo

Com as variáveis do servidor no ambiente (ou carregadas do `.env`) e a pública do GitHub em `SUPAUX_PUBLIC_KEY`:

```
python scripts/verificar_venda.py --servidor https://SEU-DOMINIO
```

Mostra `ok`, `AVISO` ou `FALHA` por item (chave privada × pública, token, Mercado Pago, endereço público, preços, site, servidor no ar). Corrija as falhas.

## 7. Ensaio com pagamento de teste

1. Com o token `TEST-…`, abra `/planos/`, contrate e pague com os cartões de teste do Mercado Pago.
2. Confirme que a página de retorno mostra a chave `SUPX-…`, que `/conta/` abre com chave + e-mail e que o pedido aparece em `GET /admin/pedidos`.
3. Se a chave não aparecer: confira o webhook no painel do Mercado Pago (entregas com erro) e os logs `docker compose logs servidor`.
4. Só depois troque para o token de **produção** e o segredo do webhook de produção, e faça um pagamento real de valor baixo.

## 8. Gerar o instalador

*Actions → Gerar executável (Windows) → Run workflow* (ou crie uma Release com a tag da versão). No computador de teste: extraia, crie o `.env`, abra o SupAux e experimente `/licenca teste` (14 dias grátis, uma vez por computador); depois `/licenca ativar SUPX-…`, `/licenca` e `/licenca renovar`.

## 9. Antes do primeiro cliente

- **Termos de uso e política de privacidade:** o projeto traz um **modelo** em `docs/legal/termos.md` e `docs/legal/privacidade.md`, escrito a partir do que o sistema realmente coleta e faz. As decisões que são da empresa ou do advogado estão marcadas com `[DEFINIR: …]` (base legal, prazos de guarda, reembolso, foro, responsabilidade). Leve os dois arquivos ao seu advogado, resolva todas as marcas, apague o aviso de modelo do topo, preencha `empresa` (razão social, CNPJ, encarregado) em `site/config.js` e rode `python scripts/gerar_site.py`. Enquanto houver pendência, `scripts/verificar_venda.py` reprova. As páginas ficam em `/termos/` e `/privacidade/`, com link no rodapé de todas as páginas.
- Nota fiscal e atendimento: com o seu contador.
- Defina como o cliente recebe o `.zip` (campo `downloadUrl` do `site/config.js`). Se o repositório for privado, use outro local de download.
- Backups: o `docker-compose.yml` já gera uma cópia por dia em `dados/backups`, mas no mesmo disco. Leve essa pasta para fora da máquina (nuvem, outro servidor) e guarde a chave privada à parte. Teste uma vez a restauração: `python -m servidor_licencas restaurar <arquivo> --forcar` (veja `servidor_licencas/README.md`).
- **Painel do fornecedor:** abra `https://<seu domínio>/admin/` e entre com o `LICENCAS_TOKEN_ADMIN`. Ele mostra licenças ativas, vagas em uso, vendas por mês, ticket médio, testes convertidos em clientes, quem vence nos próximos 30 dias (para avisar antes) e as versões do SupAux em uso. Os dados vêm de `GET /admin/resumo`. O token fica só na aba do navegador e some ao fechá-la.
- **Versões novas:** depois de gerar o `.zip`, rode `python -m servidor_licencas publicar SupAux-X.Y.Z-windows.zip`. Os clientes são avisados e instalam pelo menu da bandeja (veja `servidor_licencas/README.md`).
- Quando alguém pedir ajuda: `GET /admin/licencas/{chave}` mostra analistas e computadores; `suspender`/`reativar`/`renovar`/`vagas` resolvem o resto (veja `servidor_licencas/README.md`).
