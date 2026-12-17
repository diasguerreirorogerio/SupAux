# Banco de dados do SupAux

O SupAux consulta o banco do **cliente** em leitura (Configurações → Banco de dados). Este documento trata de
outro banco: o **do próprio SupAux**, onde ficam conversas, lembretes, notas de clientes, avaliações, notas de satisfação, etiquetas,
uso da base, lacunas, monitores, atalhos, consultas executadas e uso da IA.

Sem esse banco o SupAux guarda tudo em arquivos na pasta `data\` (modo de sempre). Com ele, vários analistas
compartilham o mesmo servidor, cada um com os seus dados (identificados pelo usuário do Windows ou por
`SUPAUX_USUARIO`) e com o que for de equipe (como as notas de clientes) visível para todos.

## O que fica em cada tabela

| Tabela | Conteúdo | Quem enxerga |
|---|---|---|
| `conversas` | histórico de cada atendimento (texto Markdown, como no arquivo) | só o analista |
| `lembretes` | lembretes e recorrentes, numerados por analista | só o analista |
| `avaliacoes` | 👍/👎 das respostas | só o analista |
| `satisfacao` | notas de 1 a 5 dos clientes (`/satisfacao`), com comentário | o analista; `/painel-equipe` mostra só a média e a quantidade de cada um |
| `uso_base`, `uso_ia` | documentos usados nas respostas; tokens por mês | só o analista |
| `monitores`, `atalhos` | monitores de consulta e atalhos de comando | só o analista |
| `notas` | notas de clientes (aparece o nome de quem anotou) | **toda a equipe** |
| `consultas_executadas` | o que rodou no banco do cliente, inclusive pela IA | o analista vê as dele; `/consultas-executadas equipe` mostra a auditoria de todos |
| `caixa` | `/passar` e `/lembrar-para`: o que colegas enviaram | o destinatário (e `/painel-equipe` mostra a atividade de todos) |
| `estado` | pequenos registros (lacunas encerradas, versão vista) | só o analista |
| `schema_version`, `arquivos_importados` | controle das migrações e das importações | — |

O que **continua em arquivos**: documentos da base de conhecimento, modelos de resposta, roteiros, consultas
`.sql`, gravações de tela e planilhas exportadas.

## Preparar o servidor (uma vez, pelo administrador)

Como superusuário do PostgreSQL:

```sql
CREATE ROLE supaux_app LOGIN PASSWORD 'troque-esta-senha';
CREATE DATABASE supaux OWNER supaux_app;
-- opcional, se preferir criar o schema você mesmo:
\c supaux
CREATE SCHEMA IF NOT EXISTS supaux AUTHORIZATION supaux_app;
```

O usuário `supaux_app` só precisa de permissão no banco `supaux`. **Não use** o usuário somente-leitura do
cliente, e não dê a `supaux_app` acesso ao banco do cliente.

## Configurar em cada computador

1. **Configurações → Banco do SupAux**: host, porta, banco (`supaux`), usuário (`supaux_app`), schema (`supaux`)
   e SSL (use `require` ou `verify-full` se o servidor sair da rede interna).
2. No `.env`: `SUPAUX_APP_DB_PASSWORD=...` (ou `SUPAUX_APP_DB_DSN` com a string completa).
3. Clique em **Testar conexão**, salve e reabra o SupAux.

Na primeira abertura o SupAux cria o schema e as tabelas e atualiza o que mudar nas versões futuras. Os
arquivos antigos de `data\` entram no banco com `/armazenamento migrar` (pode rodar mais de uma vez: o que já
entrou não é repetido).

## Importação dos arquivos antigos

Ao abrir com o banco no ar, o SupAux importa sozinho os arquivos que ainda existem em `data\\` (conversas,
lembretes, avaliações, uso, monitores, atalhos, notas, consultas executadas, lacunas). Cada arquivo importado
é **movido** (não apagado) para uma pasta `importados` ao lado dele, e o conteúdo é registrado para não entrar
duas vezes. As notas que você tinha na pasta da equipe entram junto; as dos colegas ficam para eles importarem.

Se o banco cair no meio do uso, o SupAux continua gravando em arquivo (nada se perde) e importa na abertura
seguinte. Depois de uma queda ele espera uns segundos antes de tentar de novo, para a janela não travar.

## Quando o banco cai

- O SupAux avisa, o cabeçalho do chat passa a mostrar **⚠ banco fora (usando arquivos)** e tudo continua
  sendo gravado em arquivo, sem perder nada.
- A cada minuto ele tenta o banco de novo. Quando responde, volta a gravar nele e importa sozinho o que ficou
  em arquivo; a conversa em andamento continua a mesma. Não precisa reabrir.
- `/armazenamento` mostra quantos arquivos ainda estão esperando para entrar no banco.

## Dia a dia

- `/armazenamento` mostra a situação: servidor, versão do esquema e linhas por tabela.
- Banco fora do ar na abertura: o SupAux avisa e usa os arquivos até você reabrir com o banco no ar.
- Os links do histórico abrem uma cópia de leitura em `data\\cache\\conversas` (pode apagar essa pasta).
- Retenção (LGPD): a opção "Apagar conversas com mais de N dias" apaga também do banco; os dias da pasta da
  equipe valem para as suas linhas da auditoria de consultas.
- Cópia dos seus dados: o backup do SupAux (menu da bandeja) leva uma pasta `banco/` com os seus dados do
  banco, e `/armazenamento exportar` grava a mesma cópia em `data\\exportacoes\\`. Os arquivos ficam no
  formato da pasta `data\\`; para restaurar em um banco vazio, copie o conteúdo para `data\\` e reabra.
  Não restaure num banco que ainda tem esses dados (entrariam em dobro).
- `/painel-equipe` mostra, por analista, atendimentos, tempo e avaliações (só números, nunca o conteúdo).
- Cópia de segurança do servidor inteiro: é a do próprio PostgreSQL (`pg_dump -n supaux supaux > supaux.sql`).

## Segurança

- O banco do SupAux nunca é acessível pela IA nem pelos comandos `/sql` e `/rodar`: eles só usam a conexão
  somente-leitura do banco do cliente.
- A senha fica só no `.env` (que não vai para o git), como as demais.
- O nome do schema só aceita letras minúsculas, números e `_`.
