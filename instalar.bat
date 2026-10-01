@echo off
rem ==========================================================================
rem  SupAux - instalacao no Windows (duplo clique neste arquivo)
rem  Cria o ambiente virtual .venv, instala as dependencias, gera o .env e
rem  cria atalhos na area de trabalho e no menu Iniciar.
rem  Opcoes:  /sem-pausa  (nao espera tecla no final)
rem           /ci         (sem pausa e sem atalhos; usado no CI)
rem           /equipe \\servidor\SupAux  (liga este computador a pasta da equipe)
rem  Mantenha este arquivo em ASCII e com quebras de linha CRLF.
rem ==========================================================================
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "SEM_PAUSA="
set "SEM_ATALHO="
set "EQUIPE="
:opcoes
if "%~1"=="" goto opcoes_fim
if /i "%~1"=="/sem-pausa" set "SEM_PAUSA=1"
if /i "%~1"=="/ci" (
    set "SEM_PAUSA=1"
    set "SEM_ATALHO=1"
)
if /i "%~1"=="/equipe" (
    set "EQUIPE=%~2"
    shift
)
shift
goto opcoes
:opcoes_fim

echo ==============================================
echo  SupAux - instalacao
echo ==============================================

rem 1) Python 3.12 ou 3.11 (versoes testadas no CI); senao, qualquer 3.11+
set "PY="
for %%V in (3.12 3.11) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY goto sem_python
echo Python encontrado: %PY%

rem 2) Ambiente virtual
if not exist ".venv\Scripts\python.exe" (
    echo Criando o ambiente virtual .venv ...
    %PY% -m venv .venv || goto erro
)

rem 3) Dependencias (pode levar alguns minutos)
echo Instalando dependencias...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto erro
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto erro

rem 4) Arquivo de segredos
if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Arquivo .env criado.
)

rem 5) Pasta da equipe (opcional)
if defined EQUIPE (
    ".venv\Scripts\python.exe" scripts\configurar_equipe.py "%EQUIPE%" || goto erro
)

rem 6) Atalhos
if not defined SEM_ATALHO (
    powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\criar_atalho.ps1"
)

echo.
echo ==============================================
echo  Instalacao concluida!
echo  - Abra pelo atalho "SupAux" na area de trabalho
echo    (ou de duplo clique em SupAux.pyw).
echo  - Na primeira vez o SupAux pede a chave da OpenAI
echo    (opcional: sem ela funciona em modo offline).
echo ==============================================
if not defined SEM_PAUSA pause
exit /b 0

:sem_python
echo.
echo ERRO: Python 3.11 ou mais novo nao foi encontrado.
echo Instale o Python 3.12 em https://www.python.org/downloads/
echo marcando a opcao "Add python.exe to PATH", e rode este arquivo de novo.
if not defined SEM_PAUSA pause
exit /b 1

:erro
echo.
echo ERRO durante a instalacao. Veja a mensagem acima.
if not defined SEM_PAUSA pause
exit /b 1
