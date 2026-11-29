# Jarvis voice bridge installer (Windows 10/11).
#
# Installs into D:\OpenJarvis\voice (or $env:JARVIS_VOICE_HOME):
#   - a Python venv made with the existing uv (no admin rights needed)
#   - Vosk small Russian model (~45 MB) for the "Jarvis" wake word
#   - Piper voice ru_RU-dmitri-medium (~60 MB) for offline Russian speech
#   - a shortcut in the user's Startup folder so it starts with Windows
#
# Run from a checkout of this folder:
#   powershell -ExecutionPolicy Bypass -File voice_bridge\install.ps1
# Options: -NoStartup (no autostart shortcut), -NoStart (don't launch now),
#          -Uninstall (remove the shortcut and stop the bridge; keeps files).
# The script is plain ASCII on purpose (Windows PowerShell 5.1 safe).

param(
    [switch] $NoStartup,
    [switch] $NoStart,
    [switch] $Uninstall
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is 10x faster without it

function Info($m) { Write-Host "[info] $m" -ForegroundColor Cyan }
function Ok($m)   { Write-Host "[ok]   $m" -ForegroundColor Green }
function Fail($m) { Write-Host "[fail] $m" -ForegroundColor Red; exit 1 }

$Root = if ($env:JARVIS_VOICE_HOME) { $env:JARVIS_VOICE_HOME } else { 'D:\OpenJarvis\voice' }
$Src = $PSScriptRoot
$Startup = [Environment]::GetFolderPath('Startup')
$Shortcut = Join-Path $Startup 'Jarvis Voice.lnk'

function Stop-Bridge {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
        Where-Object { $_.CommandLine -like '*jarvis_voice*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($Uninstall) {
    Stop-Bridge
    if (Test-Path $Shortcut) { Remove-Item $Shortcut -Force }
    Ok "Autostart removed and bridge stopped. Files are still in $Root."
    exit 0
}

if (-not (Test-Path (Join-Path $Src 'jarvis_voice\__main__.py'))) {
    Fail "Run this script from the voice_bridge folder of the repository."
}

# Keep everything heavy on the install drive, not C:.
$drive = Split-Path -Qualifier $Root
$ojRoot = Split-Path -Parent $Root
foreach ($kv in @{
        UV_CACHE_DIR          = (Join-Path $ojRoot 'cache\uv')
        UV_PYTHON_INSTALL_DIR = (Join-Path $ojRoot 'python')
    }.GetEnumerator()) {
    if (-not [Environment]::GetEnvironmentVariable($kv.Key, 'Process')) {
        Set-Item "Env:$($kv.Key)" $kv.Value
    }
}
New-Item -ItemType Directory -Force $Root, "$Root\models", "$Root\logs", "$Root\downloads" | Out-Null
$env:TEMP = Join-Path $Root 'downloads'; $env:TMP = $env:TEMP
Info "Install folder: $Root (free on ${drive}: $([math]::Floor((Get-PSDrive $drive.TrimEnd(':')).Free / 1GB)) GB)"

# 1. uv
$uv = $null
foreach ($c in @((Join-Path $ojRoot 'uv\uv.exe'), (Join-Path $env:USERPROFILE '.local\bin\uv.exe'))) {
    if (Test-Path $c) { $uv = $c; break }
}
if (-not $uv) { $cmd = Get-Command uv -ErrorAction SilentlyContinue; if ($cmd) { $uv = $cmd.Source } }
if (-not $uv) { Fail "uv not found. Install OpenJarvis first (it brings uv)." }
Info "Using uv: $uv"

# 2. Code
Stop-Bridge
$pkg = Join-Path $Root 'jarvis_voice'
if (Test-Path $pkg) { Remove-Item -Recurse -Force $pkg }
Copy-Item -Recurse (Join-Path $Src 'jarvis_voice') $pkg
Get-ChildItem $pkg -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
Copy-Item (Join-Path $Src 'requirements.txt') $Root -Force
Ok "Code copied to $pkg"

# 3. Python environment
$venv = Join-Path $Root '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $py)) {
    Info "Creating Python 3.12 environment..."
    & $uv venv --python 3.12 $venv
    if ($LASTEXITCODE -ne 0) { Fail "uv venv failed ($LASTEXITCODE)" }
}
Info "Installing packages (vosk, sounddevice, numpy, piper-tts)..."
& $uv pip install --python $py -r (Join-Path $Root 'requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail "uv pip install failed ($LASTEXITCODE)" }
& $py -c "import vosk, sounddevice, numpy, piper; print('imports ok')"
if ($LASTEXITCODE -ne 0) { Fail "Packages do not import - see the output above." }
Ok "Python packages ready"

# 4. Vosk model
$voskName = 'vosk-model-small-ru-0.22'
$voskDir = Join-Path $Root "models\$voskName"
if (-not (Test-Path (Join-Path $voskDir 'am'))) {
    $zip = Join-Path $Root "downloads\$voskName.zip"
    Info "Downloading Vosk Russian model (~45 MB)..."
    & curl.exe -L --retry 10 --retry-all-errors -C - -o $zip "https://alphacephei.com/vosk/models/$voskName.zip"
    if ($LASTEXITCODE -ne 0) { Fail "Vosk model download failed ($LASTEXITCODE)" }
    Expand-Archive -Path $zip -DestinationPath (Join-Path $Root 'models') -Force
    Remove-Item $zip -Force
}
Ok "Vosk model: $voskDir"

# 5. Piper voice (+ config.json on first install)
$cfg = Join-Path $Root 'config.json'
if (-not (Test-Path $cfg)) {
    $json = @"
{
  "tts": "piper",
  "piper_voice": "ru_RU-dmitri-medium",
  "voice_speed": 1.0,
  "api_url": "http://127.0.0.1:8000/v1/chat/completions",
  "api_model": "qwen3.5:2b",
  "apps": {},
  "sites": {}
}
"@
    [IO.File]::WriteAllText($cfg, $json, (New-Object Text.UTF8Encoding $false))
}
Info "Downloading the Piper voice (~60 MB, once)..."
Push-Location $Root
try {
    & $py -c "from jarvis_voice.config import load_settings as L; from jarvis_voice.tts import ensure_piper_voice as E; s=L(); E(s.models_dir, s.piper_voice); print('voice ok')"
    if ($LASTEXITCODE -ne 0) { Fail "Piper voice download failed." }
    & $py -m jarvis_voice --check
} finally { Pop-Location }
Ok "Voice ready"

# 6. Autostart + start
$pyw = Join-Path $venv 'Scripts\pythonw.exe'
if (-not $NoStartup) {
    $sh = (New-Object -ComObject WScript.Shell).CreateShortcut($Shortcut)
    $sh.TargetPath = $pyw
    $sh.Arguments = '-m jarvis_voice'
    $sh.WorkingDirectory = $Root
    $sh.WindowStyle = 7
    $sh.Description = 'Jarvis voice bridge for OpenJarvis'
    $sh.Save()
    Ok "Autostart: $Shortcut"
}
if (-not $NoStart) {
    Start-Process -FilePath $pyw -ArgumentList '-m', 'jarvis_voice' -WorkingDirectory $Root -WindowStyle Hidden
    Ok "Jarvis is listening. Say: 'Jarvis, kotoryi chas?'  Log: $Root\logs\jarvis_voice.log"
}
