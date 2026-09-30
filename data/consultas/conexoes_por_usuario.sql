-- Quantidade de conexões por usuário e estado
SELECT usename AS usuario, state AS estado, count(*) AS conexoes
FROM pg_stat_activity
WHERE backend_type = 'client backend'
GROUP BY usename, state
ORDER BY conexoes DESC
