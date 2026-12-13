param([string]$Python = 'python', [string]$Ziel = (Join-Path $PSScriptRoot 'build'), [string]$FFmpegOrdner,
      [switch]$Installer, [string]$ISCC = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe")
$ErrorActionPreference = 'Stop'
$Ziel = [IO.Path]::GetFullPath($Ziel)
New-Item -ItemType Directory -Force -Path $Ziel | Out-Null
$version = & $Python -c 'import runpy,sys; print(runpy.run_path(sys.argv[1])["VERSION"])' "$PSScriptRoot/version.py"
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Ungültige Spurwerk-Version.' }
$parts = $version.Replace('.', ',')
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($parts,0), prodvers=($parts,0), mask=63, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)),
  kids=[StringFileInfo([StringTable('040704B0', [
    StringStruct('ProductName','Spurwerk'), StringStruct('FileDescription','Spurwerk'),
    StringStruct('FileVersion','$version'), StringStruct('ProductVersion','$version'),
    StringStruct('OriginalFilename','Spurwerk.exe')])]), VarFileInfo([VarStruct('Translation',[1031,1200])])])
"@ | Set-Content -LiteralPath "$Ziel/version.txt" -Encoding ASCII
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
    --icon "$PSScriptRoot/songstudio.ico" --version-file "$Ziel/version.txt" `
    --add-data "$ffmpeg;ffmpeg" --add-data "$license;ffmpeg" `
    --add-data "$PSScriptRoot/songstudio.ico;." --add-binary "$PSScriptRoot/x42/fat1.dll;x42" `
    --add-data "$PSScriptRoot/x42/COPYING;x42" --add-data "$PSScriptRoot/medien;medien" --distpath "$Ziel/dist" `
    --workpath "$Ziel/work" --specpath "$Ziel" "$PSScriptRoot/songstudio.py"
if ($LASTEXITCODE -ne 0) { throw 'Spurwerk konnte nicht gebaut werden.' }
Write-Output "Fertig: $Ziel/dist/Spurwerk.exe"
if ($Installer) {
    & $ISCC /Q "/DVersion=$version" "/DDist=$Ziel\dist" "/O$Ziel\dist" "$PSScriptRoot/Spurwerk.iss"
    if ($LASTEXITCODE -ne 0) { throw 'Installer konnte nicht gebaut werden.' }
    Write-Output "Fertig: $Ziel/dist/Spurwerk-Setup.exe"
}

