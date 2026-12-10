param([string]$Python = 'python', [string]$Ziel = (Join-Path $PSScriptRoot 'build'), [string]$FFmpegOrdner)
$ErrorActionPreference = 'Stop'
$Ziel = [IO.Path]::GetFullPath($Ziel)
New-Item -ItemType Directory -Force -Path $Ziel | Out-Null
$ffmpeg = Join-Path $PSScriptRoot '../StudioLaufzeit/ffmpeg/ffmpeg.exe'
$license = Join-Path $PSScriptRoot '../StudioLaufzeit/ffmpeg/LICENSE'
if ($FFmpegOrdner -or !(Test-Path -LiteralPath $ffmpeg)) {
    if (!$FFmpegOrdner) { $FFmpegOrdner = Join-Path $env:ProgramData 'chocolatey/lib/ffmpeg/tools/ffmpeg' }
    $ffmpeg = Join-Path $FFmpegOrdner 'bin/ffmpeg.exe'
    $license = Join-Path $FFmpegOrdner 'LICENSE'
}
if (!(Test-Path -LiteralPath $ffmpeg) -or !(Test-Path -LiteralPath $license)) {
    throw 'Bitte den FFmpeg-Distributionsordner mit bin/ffmpeg.exe und LICENSE als -FFmpegOrdner angeben.'
}
& $Python -m PyInstaller --noconfirm --windowed --onefile --name Spurwerk `
    --icon "$PSScriptRoot/songstudio.ico" `
    --add-data "$ffmpeg;ffmpeg" --add-data "$license;ffmpeg" `
    --add-data "$PSScriptRoot/songstudio.ico;." --add-binary "$PSScriptRoot/x42/fat1.dll;x42" `
    --add-data "$PSScriptRoot/x42/COPYING;x42" --add-data "$PSScriptRoot/medien;medien" --distpath "$Ziel/dist" `
    --workpath "$Ziel/work" --specpath "$Ziel" "$PSScriptRoot/songstudio.py"
if ($LASTEXITCODE -ne 0) { throw 'Spurwerk konnte nicht gebaut werden.' }
Write-Output "Fertig: $Ziel/dist/Spurwerk.exe"

