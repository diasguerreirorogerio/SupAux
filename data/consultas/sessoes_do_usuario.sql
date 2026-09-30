-- Sessões abertas de um usuário do banco (ex.: usuario=erp_app)
SELECT pid, client_addr AS ip, application_name AS aplicacao, state AS estado,
       date_trunc('second', now() - backend_start) AS conectado_ha, left(query, 150) AS ultima_consulta
FROM pg_stat_activity
WHERE usename = :usuario
ORDER BY backend_start
