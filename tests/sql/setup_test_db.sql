-- Banco de teste usado por tests/test_database_integration.py (CI e local).
CREATE TABLE IF NOT EXISTS usuarios (
    id serial PRIMARY KEY,
    login text,
    bloqueado_ate timestamptz,
    senha_expira_em date
);
TRUNCATE usuarios RESTART IDENTITY;
INSERT INTO usuarios (login, bloqueado_ate, senha_expira_em) VALUES
    ('maria', now() + interval '20 minutes', '2026-12-31'),
    ('joao', NULL, '2026-01-01');

-- Função que ESCREVE: prova que a sessão read-only barra até superusuário
CREATE OR REPLACE FUNCTION apagar_usuarios() RETURNS int
    LANGUAGE sql AS 'DELETE FROM usuarios RETURNING 1';

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'leitor') THEN
        CREATE ROLE leitor LOGIN PASSWORD 'supaux';
    END IF;
END $$;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO leitor;
