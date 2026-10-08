@echo off
rem ==========================================================================
rem  SupAux - atualizar para a versao nova (duplo clique neste arquivo)
rem  Baixa a versao nova do GitHub, guarda a atual em data\atualizacoes e troca
rem  os arquivos do programa. Nao mexe em data\, .env nem .venv.
rem  Opcoes:  --zip arquivo.zip   usa um ZIP ja baixado
rem           --forcar            reinstala mesmo sendo a mesma versao
rem  Mantenha este arquivo em ASCII e com quebras de linha CRLF.
rem  Tudo fica num bloco so: o cmd le o bloco inteiro antes de rodar, porque
rem  este proprio arquivo e substituido durante a atualizacao.
rem ==========================================================================
cd /d "%~dp0"
(
    set "PYTHONUTF8=1"
    if not exist ".venv\Scripts\python.exe" (
        echo O SupAux nao foi instalado nesta pasta. Rode instalar.bat primeiro.
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" scripts\atualizar.py %*
    if errorlevel 1 (
        echo.
        echo A atualizacao nao foi concluida. Veja a mensagem acima.
    )
    pause
    exit /b
)
