param([string]$Phase, [string]$Pw)
$base = 'http://127.0.0.1:18891'
$folder = Join-Path $env:USERPROFILE 'Desktop\myproject'
$tok = (Invoke-RestMethod -Method Post -Uri "$base/api/auth/login" -ContentType 'application/json' -Body (@{username='unsloth'; password=$Pw} | ConvertTo-Json)).access_token
$h = @{ Authorization = "Bearer $tok" }
if ($Phase -eq 'pick') {
  New-Item -ItemType Directory -Force $folder | Out-Null
  Set-Content (Join-Path $folder 'main.py') "print('hi')"
  $now = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
  Invoke-RestMethod -Method Post -Uri "$base/api/chat/projects" -Headers $h -ContentType 'application/json' -Body (@{id='wfp'; name='My project'; createdAt=$now; updatedAt=$now} | ConvertTo-Json) | Out-Null
  try { Invoke-RestMethod -Method Put -Uri "$base/api/chat/projects/wfp/working-folder" -Headers $h -ContentType 'application/json' -Body (@{serverPath=$folder} | ConvertTo-Json) | Out-Null } catch { Write-Host "APIRES pick error: $($_.ErrorDetails.Message)" }
}
$p = Invoke-RestMethod -Uri "$base/api/chat/projects/wfp" -Headers $h
$f = Invoke-RestMethod -Uri "$base/api/chat/projects/wfp/files" -Headers $h
Write-Host "APIRES $Phase workingFolder=$($p.workingFolder) status=$($p.workingFolderStatus) files_root=$($f.root) chosen=$($f.chosen) entries=$(($f.entries | ForEach-Object name) -join ',')"
