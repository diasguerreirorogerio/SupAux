# Sistema lento para o cliente

1. Confirme o escopo: é lento para todos os usuários ou só para um? Em todas as telas ou numa específica?
2. Veja se há consultas longas no banco: `/rodar sessoes_lentas minutos=2`.
3. Verifique bloqueios entre sessões: `/rodar bloqueios`. Se houver, anote o `pid` bloqueador e quem é o usuário.
4. Veja quantas conexões cada usuário tem: `/rodar conexoes_por_usuario` (conexões demais de um mesmo usuário indicam sessões presas).
5. Se o problema for de um usuário só, veja as sessões dele: `/rodar sessoes_do_usuario usuario=<login do banco>`.
6. Se nada aparecer no banco, peça ao cliente o horário exato da lentidão e o log da aplicação (arraste o .log no chat).
7. Registre o que encontrou: `/nota <cliente> | <resumo>` e, se resolveu, salve a resposta na base (botão direito → Salvar na base).
