param([string]$InputDocx,[string]$OutputPdf)
$ErrorActionPreference='Stop'
$wordApp=$null
$wordDoc=$null
try {
    Write-Output 'Creating Word instance'
    $wordApp=New-Object -ComObject Word.Application
    $wordApp.Visible=$false
    $wordApp.DisplayAlerts=0
    $wordApp.AutomationSecurity=3
    $printerArgs=@{Printer='Microsoft Print to PDF';DoNotSetAsSysDefault=1}
    try {
        $wordApp.WordBasic.GetType().InvokeMember('FilePrintSetup',[System.Reflection.BindingFlags]::InvokeMethod,$null,$wordApp.WordBasic,@('Microsoft Print to PDF',1),$null,[System.Globalization.CultureInfo]::InvariantCulture,@('Printer','DoNotSetAsSysDefault')) | Out-Null
        Write-Output 'Selected local printer for this Word instance'
    } catch {Write-Output 'Retained existing printer selection'}
    Write-Output 'Opening document read only'
    $wordDoc=$wordApp.Documents.Open($InputDocx,$false,$true)
    Write-Output 'Exporting document to PDF'
    $wordDoc.ExportAsFixedFormat($OutputPdf,17)
    Write-Output "Exported to $OutputPdf"
} finally {
    if ($null -ne $wordDoc) {try {$wordDoc.Close(0)} catch {}; [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($wordDoc)}
    if ($null -ne $wordApp) {try {$wordApp.Quit()} catch {}; [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($wordApp)}
}
