# Manual do ERP — Problemas de login (EXEMPLO)

> Arquivo de exemplo para testar a base de conhecimento. Substitua pelos seus manuais.

## Erro 1045 — Acesso negado ao efetuar login

Ocorre quando o usuário digita a senha errada mais de 5 vezes e a conta é bloqueada
temporariamente (campo `bloqueado_ate` na tabela `usuarios`).

Passos de diagnóstico:
1. Verifique se a conta está bloqueada: `SELECT login, bloqueado_ate FROM usuarios WHERE login = '<login>'`.
2. Se `bloqueado_ate` for maior que a hora atual, aguarde 30 minutos ou peça ao administrador para desbloquear.
3. Confira se a senha expirou (campo `senha_expira_em`).

## Erro 2002 — Servidor de licenças indisponível

A estação não consegue falar com o serviço de licenças na porta 7070.
Verifique o firewall e se o serviço `LicenseServer` está em execução no servidor.
