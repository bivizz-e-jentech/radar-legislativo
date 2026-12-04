# Exporta cada slide do .pptx para PNG usando o PowerPoint instalado (QA visual).
param([string]$Arquivo = "$PSScriptRoot\radar-legislativo-pitch.pptx", [string]$Saida = "$PSScriptRoot\render")
New-Item -ItemType Directory -Force -Path $Saida | Out-Null
Get-ChildItem $Saida -Filter *.png | Remove-Item
$app = New-Object -ComObject PowerPoint.Application
$pres = $app.Presentations.Open((Resolve-Path $Arquivo).Path, $true, $false, $false)
$i = 1
foreach ($s in $pres.Slides) { $s.Export("$Saida\slide-$i.png", "PNG", 1600, 900); $i++ }
$pres.Close(); $app.Quit()
Write-Output "exportados: $($i - 1)"
