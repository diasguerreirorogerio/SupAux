-- As 20 maiores tabelas do banco (dados + índices)
SELECT schemaname AS esquema, relname AS tabela,
       pg_size_pretty(pg_total_relation_size(relid)) AS tamanho_total,
       n_live_tup AS linhas_estimadas
FROM pg_stat_user_tables
ORDER BY pg_total_relation_size(relid) DESC
LIMIT 20
