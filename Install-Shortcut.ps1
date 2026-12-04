param([string]$DestinationDirectory = [Environment]::GetFolderPath('DesktopDirectory'))
$ErrorActionPreference = 'Stop'
$target = Join-Path $DestinationDirectory 'Codex Monitor.lnk'
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($target)
$link.TargetPath = (Get-Command pythonw.exe).Source
$link.Arguments = '"' + (Join-Path $PSScriptRoot 'desktop.py') + '"'
$link.WorkingDirectory = $PSScriptRoot
$link.Description = 'Open the local Codex activity dashboard'
$link.Save()
Get-Item -LiteralPath $target | Select-Object FullName
