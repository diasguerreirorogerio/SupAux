-- EXEMPLO: consultas úteis de diagnóstico

-- Sessões ativas há mais de 5 minutos (possível travamento)
SELECT pid, usename, state, now() - query_start AS duracao, query
FROM pg_stat_activity
WHERE state <> 'idle' AND now() - query_start > interval '5 minutes'
ORDER BY duracao DESC;

-- Bloqueios entre sessões (quem está travando quem)
SELECT bloqueado.pid AS pid_bloqueado, bloqueador.pid AS pid_bloqueador, bloqueado.query
FROM pg_stat_activity bloqueado
JOIN pg_stat_activity bloqueador ON bloqueador.pid = ANY(pg_blocking_pids(bloqueado.pid));
