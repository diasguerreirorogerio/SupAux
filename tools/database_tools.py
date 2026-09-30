"""Tool de consulta ao PostgreSQL (estritamente read-only).

A implementar na FASE 2. Defesa em camadas planejada:
1. Validação sintática com sqlglot: apenas uma instrução, e ela deve ser SELECT
   (ou WITH ... SELECT); bloqueia INSERT/UPDATE/DELETE/DDL/COPY/CALL/DO, SELECT
   ... INTO, FOR UPDATE e funções perigosas (pg_sleep, dblink, lo_*, etc.).
2. Transação READ ONLY (`SET TRANSACTION READ ONLY`) + `statement_timeout`.
3. Usuário de banco com GRANT apenas de SELECT (defesa no próprio servidor).
4. Limite de linhas retornadas ao LLM.
"""
