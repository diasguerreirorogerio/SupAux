# Cria atalhos do SupAux na area de trabalho e no menu Iniciar.
# Chamado pelo instalar.bat; pode ser executado de novo a qualquer momento.
# Mantenha este arquivo em ASCII.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$python = Join-Path $root ".venv\Scripts\python.exe"
$mainPy = Join-Path $root "main.py"
$icon = Join-Path $root "build\supaux.ico"

if (-not (Test-Path $pythonw)) {
    Write-Host "Ambiente .venv nao encontrado. Rode o instalar.bat primeiro."
    exit 1
}

# Icone gerado com o mesmo desenho do app (gui/theme.py); falha aqui nao impede o atalho
try {
    & $python -c "import sys; sys.path.insert(0, r'$root\scripts'); import build_exe; build_exe.make_icon()"
} catch {
    Write-Host "Aviso: nao foi possivel gerar o icone ($_)."
}

$shell = New-Object -ComObject WScript.Shell
$targets = @(
    [Environment]::GetFolderPath("Desktop"),
    [Environment]::GetFolderPath("Programs")
)
foreach ($folder in $targets) {
    $lnk = $shell.CreateShortcut((Join-Path $folder "SupAux.lnk"))
    $lnk.TargetPath = $pythonw
    $lnk.Arguments = '"' + $mainPy + '"'
    $lnk.WorkingDirectory = $root
    $lnk.Description = "SupAux - Agente de suporte tecnico"
    if (Test-Path $icon) { $lnk.IconLocation = $icon }
    $lnk.Save()
    Write-Host "Atalho criado: $(Join-Path $folder 'SupAux.lnk')"
}
