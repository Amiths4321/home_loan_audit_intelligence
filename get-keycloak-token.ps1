
$ErrorActionPreference = "Stop"

# Keycloak configuration
$tokenUrl = "http://localhost:8081/realms/heronidp/protocol/openid-connect/token"
$clientId = "heronidp-api"

Write-Host "Enter the Keycloak client secret."
$secureSecret = Read-Host "Client Secret" -AsSecureString

$secretPointer = [IntPtr]::Zero
$clientSecret = $null

try {
    $secretPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR(
        $secureSecret
    )

    $clientSecret = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
        $secretPointer
    )

    $body = @{
        grant_type    = "client_credentials"
        client_id     = $clientId
        client_secret = $clientSecret
    }

    $tokenResponse = Invoke-RestMethod `
        -Uri $tokenUrl `
        -Method Post `
        -ContentType "application/x-www-form-urlencoded" `
        -Body $body

    if ([string]::IsNullOrWhiteSpace($tokenResponse.access_token)) {
        throw "Keycloak did not return an access token."
    }

    # Make token available in the current PowerShell session
    $global:accessToken = $tokenResponse.access_token

    $global:headers = @{
        Authorization = "Bearer $global:accessToken"
    }

    Write-Host ""
    Write-Host "SUCCESS: Access token received."
    Write-Host "Token expires in $($tokenResponse.expires_in) seconds."
    Write-Host "You can now call the HeronIDP API."
}
catch {
    Write-Host ""
    Write-Host "TOKEN REQUEST FAILED:"
    Write-Host $_.Exception.Message
}
finally {
    if ($secretPointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR(
            $secretPointer
        )
    }

    $clientSecret = $null
    $body = $null
}
