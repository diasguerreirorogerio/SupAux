# Banco de dados do SupAux

O SupAux consulta o banco do **cliente** em leitura (Configurações → Banco de dados). Este documento trata de
outro banco: o **do próprio SupAux**, onde ficam conversas, lembretes, notas de clientes, avaliações, etiquetas,
uso da base, lacunas, monitores, atalhos, consultas executadas e uso da IA.

Sem esse banco o SupAux guarda tudo em arquivos na pasta `data\` (modo de sempre). Com ele, vários analistas
compartilham o mesmo servidor, cada um com os seus dados (identificados pelo usuário do Windows ou por
`SUPAUX_USUARIO`) e com o que for de equipe (como as notas de clientes) visível para todos.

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

## Dia a dia

- `/armazenamento` mostra a situação: servidor, versão do esquema e linhas por tabela.
- Banco fora do ar na abertura: o SupAux avisa e usa os arquivos até você reabrir com o banco no ar.
- Cópia de segurança: é a do próprio PostgreSQL (`pg_dump -n supaux supaux > supaux.sql`).

## Segurança

- O banco do SupAux nunca é acessível pela IA nem pelos comandos `/sql` e `/rodar`: eles só usam a conexão
  somente-leitura do banco do cliente.
- A senha fica só no `.env` (que não vai para o git), como as demais.
- O nome do schema só aceita letras minúsculas, números e `_`.
