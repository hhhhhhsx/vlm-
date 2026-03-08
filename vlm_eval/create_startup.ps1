$WshShell = New-Object -ComObject WScript.Shell
$StartupPath = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\VLM_Eval_Services.lnk"
$Shortcut = $WshShell.CreateShortcut($StartupPath)
$Shortcut.TargetPath = "D:\python3.10\pythonw.exe"
$Shortcut.Arguments = '"c:\Users\13454\Downloads\vlm_eval\vlm_eval\start_services.pyw"'
$Shortcut.WorkingDirectory = "c:\Users\13454\Downloads\vlm_eval\vlm_eval"
$Shortcut.Description = "VLM Eval SSH Tunnel and HTTP Server"
$Shortcut.Save()
Write-Host "Startup shortcut created at: $StartupPath"
