# Implantação do SupAux na empresa (guia para a TI)

Este guia leva o SupAux de "instalado no computador de um analista" para "equipe
inteira usando, com configuração central". Cada analista continua com o SupAux no
próprio computador (ícone na bandeja), e tudo o que é da equipe fica numa **pasta
compartilhada** na rede.

```
           ┌──────────────────────────┐
           │  \\servidor\SupAux        │  pasta da equipe (SMB)
           │  base, consultas, notas,  │
           │  auditoria, versao.txt,   │
           │  configuracao_padrao.json │
           └────────────┬─────────────┘
       ┌────────────────┼────────────────┐
  [SupAux analista 1] [analista 2] … [analista N]  ← cada um no seu computador
       │                │                │
       ├── PostgreSQL (usuário só leitura)
       ├── IA: OpenAI ou gateway da empresa
       └── SMTP / sistema de chamados
```

## 1. Pasta da equipe

1. Crie um compartilhamento, por exemplo `\\servidor\SupAux`.
2. Monte a estrutura (uma vez):

   ```
   .venv\Scripts\python scripts\configurar_equipe.py \\servidor\SupAux --criar
   ```

   Cria `base\`, `consultas\`, `modelos\`, `roteiros\`, `notas\`, `auditoria\` e um
   `LEIA-ME.txt` explicando cada uma.
3. **Permissões sugeridas:**

   | Pasta | Analistas | TI / coordenação |
   |---|---|---|
   | `base\`, `consultas\`, `modelos\`, `roteiros\`, `glossario.txt`, `atalhos.txt` | leitura | leitura e escrita |
   | `notas\`, `auditoria\`, `caixa\`, `licencas\` | leitura e escrita | leitura e escrita |
   | `versao.txt`, `configuracao_padrao.json` | leitura | leitura e escrita |

   Cada analista só grava nos próprios arquivos (`notas\<cliente>\<analista>.md`,
   `auditoria\<analista>_<computador>.jsonl`), então não há conflito de gravação.
   Para restringir mais, dê a cada analista permissão só de criar e alterar os próprios
   arquivos (CREATOR OWNER) em `notas\` e `auditoria\`.

## 2. Banco de dados (PostgreSQL)

Crie um usuário **somente leitura** para o suporte. O SupAux já bloqueia qualquer
escrita, mas a permissão no banco é a garantia final:

```sql
CREATE ROLE suporte_leitura LOGIN PASSWORD '...';
GRANT CONNECT ON DATABASE erp TO suporte_leitura;
GRANT USAGE ON SCHEMA public TO suporte_leitura;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO suporte_leitura;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO suporte_leitura;
-- opcional, para o /saude-banco ver as consultas de todos:
GRANT pg_read_all_stats TO suporte_leitura;
```

A senha vai no `.env` de cada computador (`PG_PASSWORD` ou `PG_PASSWORD_<PERFIL>`),
nunca na pasta da equipe.

## 3. IA central (opcional, recomendado)

Sem um gateway, cada computador precisa da própria chave da OpenAI. Com um gateway da
empresa, ninguém tem chave pessoal, e custo e logs ficam num lugar só:

| Opção | Quando usar |
|---|---|
| **Azure OpenAI** | A empresa já usa Azure; dados ficam no tenant da empresa. |
| **LiteLLM** (proxy) | Centraliza chave, limites de gasto e log de várias equipes. |
| **Ollama / LM Studio** | Modelo rodando num servidor interno: dados não saem da rede. |

No SupAux: Configurações → IA / RAG → **Provedor: compatível com a OpenAI**, com o
endereço do gateway (ex.: `http://ia.empresa.local:4000/v1`) e o modelo. Use o botão
**Testar IA**. Se o gateway exigir chave, ela vai no `OPENAI_API_KEY` do `.env`.

## 4. Configuração padrão da empresa

1. Num computador, configure o SupAux como a equipe deve usar: perfis de banco,
   provedor de IA, pasta da equipe, servidor de e-mail, domínios permitidos, sistema de
   chamados, retenção do histórico…
2. Configurações → **Exportar…** e salve como
   `\\servidor\SupAux\configuracao_padrao.json`.

Cada SupAux aplica esse arquivo **na primeira abertura e sempre que ele mudar**. A TI
altera o arquivo e todos recebem a mudança ao abrir o SupAux, com um aviso no chat.
Preferências pessoais (tema, atalhos, tamanho da letra, notificações) nunca são
alteradas, e o arquivo não contém senhas.

## 5. Instalar nos computadores

**Com Python (instalar.bat):** extraia o SupAux em `C:\SupAux` e rode:

```
instalar.bat /sem-pausa /equipe \\servidor\SupAux
```

O instalador cria o ambiente, os atalhos e grava `SUPAUX_EQUIPE` no `.env`. Ao abrir,
o SupAux adota a pasta e aplica a configuração padrão. Depois, só falta a senha do
banco (e a chave da IA, se não houver gateway) no `.env`.

**Sem Python (executável):** gere o pacote com `python scripts\build_exe.py` (pasta
`dist\SupAux`), copie para os computadores (GPO, SCCM/Intune ou pasta de rede) e
crie ao lado do `SupAux.exe` um `.env` com:

```
SUPAUX_EQUIPE=\\servidor\SupAux
PG_PASSWORD=...
```

**Gerando o `.exe` pelo GitHub (sem instalar nada):**

1. No GitHub: aba **Actions** → **Gerar executável (Windows)** → **Run workflow**.
2. Em cerca de 5 a 10 minutos, o resultado aparece na própria execução, em **Artifacts**:
   `SupAux-<versão>-windows.zip` (mais o arquivo `.sha256`).
3. Para uma versão publicada: **Releases** → **Draft a new release** → crie a tag igual à
   versão do código, com `v` na frente (ex.: `v0.43.0`) → **Publish**. O `.zip` é anexado à
   Release sozinho.

A rotina (`.github/workflows/build-exe.yml`) monta o pacote num Windows do GitHub e **abre o
programa por dentro** (`SupAux.exe --selftest`, sem IA nem bandeja) antes de liberar o `.zip`:
confere o agente, os comandos, o bloqueio de escrita no banco, o manual, as novidades e a janela
do chat. Se qualquer item falhar, a execução fica vermelha e nada é publicado. Para o
`.exe` de um computador, extraia o `.zip`, crie o `.env` ao lado do `SupAux.exe` e abra.

Para conferir em cada computador: digite `/equipe` no chat (mostra analista, pasta,
configuração padrão e versão) e `/diagnostico` (testa IA, banco, e-mail e pastas).

## 6. Atualizar a equipe

1. Publique a versão nova (ZIP ou `dist\SupAux`) num local da rede.
2. Escreva em `\\servidor\SupAux\versao.txt`:

   ```
   0.38.0
   Nova versão disponível em \\servidor\SupAux\instalador. Rode instalar.bat de novo.
   ```

Em cada computador instalado pelo código-fonte, a atualização é um duplo clique em
`atualizar.bat`: baixa a versão nova (ou `atualizar.bat --zip \\servidor\SupAux\SupAux-main.zip`
sem internet), guarda a anterior e mantém `data\`, `.env` e `.venv`.

Quem estiver com versão anterior vê o aviso ao abrir e também com o SupAux aberto
(conferido a cada 4 horas). Configurações, notas e histórico são mantidos na
atualização.

## 7. Licença (versão comercial)

- A licença é um arquivo `licenca.json` assinado pelo fornecedor. Coloque-o em
  `\\servidor\SupAux\licenca.json` e todos os analistas ficam cobertos (ou ative em cada computador
  com `/licenca ativar <arquivo>`).
- `/licenca` mostra validade e analistas em uso × contratados. Cada analista registra o uso em
  `licencas\` (leitura e escrita para os analistas).
- Sem licença: 14 dias de teste. Aviso 15 dias antes de vencer e 15 dias de tolerância depois; em
  seguida banco, IA e equipe são bloqueados. Manual, busca, notas e histórico continuam liberados.
- Com servidor de licenças, a TI ativa com a chave: `/licenca ativar SUPX-XXXX-XXXX-XXXX` (o SupAux precisa alcançar o endereço do servidor, configurado no build ou em `SUPAUX_SERVIDOR_LICENCAS` no `.env`). Para renovar, `/licenca renovar` mostra o link de pagamento do Mercado Pago e, depois de pagar, `/licenca atualizar` (a renovação também é automática ao abrir). O cliente também renova e baixa o arquivo da licença no site, em **Minha conta**. Libere a saída HTTPS desse endereço no firewall.
- Passar do número de vagas apenas avisa (com servidor, ele recusa o analista excedente). O relógio do computador voltado para trás não prorroga a licença.

## 8. Auditoria e LGPD

- **O que fica registrado:** em `auditoria\` fica cada consulta ao banco (via `/sql`,
  `/rodar` ou IA), com analista, computador, banco, linhas, tempo e erro. Os resultados
  das consultas **nunca** são gravados. Ver no SupAux: `/consultas-executadas equipe`.
- **Retenção:** defina `Apagar dados da equipe com mais de N dias` (ex.: 365) na configuração padrão. Cada analista limpa só os próprios arquivos de `auditoria\` e os itens lidos da própria `caixa\`.
- **Notas de clientes:** ficam em `notas\`. Defina com o DPO por quanto tempo guardar, e
  restrinja o acesso à pasta à equipe de suporte.
- **Dados enviados à IA:** CPF, CNPJ, e-mail, telefone e cartão são mascarados antes de
  ir para a IA (opção ligada por padrão).
- **Senhas e chaves:** ficam só no `.env` de cada computador. Não vão para backups,
  exportações nem para a pasta da equipe.

- **Painel do gestor:** `/painel-equipe [hoje|semana|mes|N]` resume a auditoria e as notas
  da pasta da equipe por analista (consultas, erros, tempo, notas). `/exportar` leva ao Excel.

## Checklist rápido

- [ ] Pasta `\\servidor\SupAux` criada com `configurar_equipe.py --criar` e permissões
- [ ] Usuário PostgreSQL somente leitura
- [ ] Gateway de IA (ou chaves individuais)
- [ ] `configuracao_padrao.json` exportado para a pasta da equipe
- [ ] SupAux instalado com `/equipe` (ou `.env` com `SUPAUX_EQUIPE`)
- [ ] `/equipe` e `/diagnostico` conferidos num computador
- [ ] `versao.txt` publicado
- [ ] Licença do SupAux (`licenca.json` na pasta da equipe), se o build for comercial
