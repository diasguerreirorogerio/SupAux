-- Sessões travadas por outras (quem bloqueia quem)
SELECT bloqueada.pid AS pid_bloqueado, bloqueada.usename AS usuario_bloqueado,
       bloqueadora.pid AS pid_bloqueador, bloqueadora.usename AS usuario_bloqueador,
       date_trunc('second', now() - bloqueada.query_start) AS esperando_ha,
       left(bloqueada.query, 150) AS consulta_bloqueada
FROM pg_stat_activity bloqueada
JOIN pg_stat_activity bloqueadora ON bloqueadora.pid = ANY(pg_blocking_pids(bloqueada.pid))
ORDER BY esperando_ha DESC
