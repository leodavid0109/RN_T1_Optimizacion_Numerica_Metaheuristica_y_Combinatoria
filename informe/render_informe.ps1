param(
    [string]$DocumentPath = 'docs/Informe_Trabajo1.docx',
    [string]$OutputDirectory = 'results/publication_checks/20261209'
)
$ErrorActionPreference = 'Stop'
$resolvedDocument = (Resolve-Path -LiteralPath $DocumentPath).Path
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
$resolvedOutput = (Resolve-Path -LiteralPath $OutputDirectory).Path
$pdfPath = Join-Path $resolvedOutput 'Informe_Trabajo1.pdf'
$wordApp = $null
$wordDoc = $null
$exported = $false
try {
    $wordApp = New-Object -ComObject Word.Application
    $wordApp.Visible = $false
    $wordApp.DisplayAlerts = 0
    $wordApp.AutomationSecurity = 3
    $wordDoc = $wordApp.Documents.Open($resolvedDocument, $false, $false)
    $wordDoc.Repaginate()
    foreach ($toc in $wordDoc.TablesOfContents) { $toc.Update() }
    $wordDoc.Repaginate()
    foreach ($toc in $wordDoc.TablesOfContents) { $toc.UpdatePageNumbers() }
    $wordDoc.Save()
    $wordDoc.ExportAsFixedFormat($pdfPath, 17)
    $exported = $true
    Write-Output $pdfPath
} finally {
    if ($null -ne $wordDoc) {
        try { $wordDoc.Close(0) } catch { if (-not $exported) { throw } }
    }
    if ($null -ne $wordApp) {
        try { $wordApp.Quit() } catch { if (-not $exported) { throw } }
    }
}
