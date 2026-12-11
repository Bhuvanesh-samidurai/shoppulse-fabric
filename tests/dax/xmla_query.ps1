# Run one DAX expression on a deployed semantic model over the XMLA endpoint, as a service principal.
# Used by tests/dax/test_kpis.py. Credentials come from AZURE_TENANT_ID / AZURE_CLIENT_ID / AZURE_CLIENT_SECRET
# (environment, never arguments). Prints the single value. Needs PowerShell 7 (pwsh; the connection fails under
# Windows PowerShell 5.1) and the ADOMD.NET client (ships with SSMS); set SHOPPULSE_ADOMD_DLL / SHOPPULSE_MSAL_DLL
# (Microsoft.Identity.Client 4.65) to point at them if not found.
param(
    [Parameter(Mandatory)][string]$Workspace,
    [Parameter(Mandatory)][string]$Model,
    [string]$Expression,   # one value: EVALUATE ROW("v", <expression>)
    [string]$Query,        # or a full DAX query; rows are printed as JSON
    [string]$Role          # run the query under this RLS role (the connection's Roles property)
)
$ErrorActionPreference = "Stop"

$dll = $env:SHOPPULSE_ADOMD_DLL
if (-not $dll) {
    $dll = Get-ChildItem "C:\Program Files*\Microsoft SQL Server Management Studio*", "C:\Program Files*\Microsoft.NET\ADOMD.NET", "C:\Program Files*\Microsoft Power BI Desktop" `
        -Recurse -Filter "Microsoft.AnalysisServices.AdomdClient.dll" -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty FullName
}
if (-not $dll) { throw "ADOMD.NET client not found; set SHOPPULSE_ADOMD_DLL" }
# ADOMD needs Microsoft.Identity.Client 4.65 for service-principal sign-in; SSMS keeps it in a sibling Binn folder.
$msal = $env:SHOPPULSE_MSAL_DLL
if (-not $msal) {
    $msal = Get-ChildItem "C:\Program Files*\Microsoft SQL Server Management Studio*" -Recurse -Filter "Microsoft.Identity.Client.dll" -ErrorAction SilentlyContinue |
        Where-Object { $_.VersionInfo.FileVersion -like "4.65*" } | Select-Object -First 1 -ExpandProperty FullName
}
if ($msal) { [void][Reflection.Assembly]::LoadFrom($msal) }
Add-Type -Path $dll

$cs = "Data Source=powerbi://api.powerbi.com/v1.0/myorg/$Workspace;Initial Catalog=$Model;" +
      "User ID=app:$($env:AZURE_CLIENT_ID)@$($env:AZURE_TENANT_ID);Password=$($env:AZURE_CLIENT_SECRET)"
if ($Role) { $cs += ";Roles=$Role" }
$conn = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection($cs)
$conn.Open()
try {
    $cmd = $conn.CreateCommand()
    $cmd.CommandText = if ($Query) { $Query } else { "EVALUATE ROW(""v"", $Expression)" }
    $reader = $cmd.ExecuteReader()
    if ($Query) {
        $rows = @()
        while ($reader.Read()) {
            $o = [ordered]@{}
            for ($i = 0; $i -lt $reader.FieldCount; $i++) { $o[$reader.GetName($i)] = $reader.GetValue($i) }
            $rows += [pscustomobject]$o
        }
        ConvertTo-Json -InputObject @($rows) -Compress
    } elseif ($reader.Read()) {
        $v = $reader.GetValue(0)
        if ($null -eq $v) { "null" } else { [string]::Format([cultureinfo]::InvariantCulture, "{0}", $v) }
    } else { "null" }
    $reader.Close()
} finally { $conn.Close() }
