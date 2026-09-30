-- Consultas em execução há mais tempo que o limite (ex.: minutos=5)
SELECT pid, usename AS usuario, application_name AS aplicacao, state AS estado,
       date_trunc('second', now() - query_start) AS duracao, left(query, 200) AS consulta
FROM pg_stat_activity
WHERE state <> 'idle'
  AND pid <> pg_backend_pid()
  AND now() - query_start > make_interval(mins => :minutos::int)
ORDER BY duracao DESC
