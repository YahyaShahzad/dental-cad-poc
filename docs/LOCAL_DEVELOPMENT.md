# Local development

Run these commands in `C:\Users\MEHTAB\Desktop\dental-cad\dental-cad-poc` with Docker Desktop running:

```powershell
$localDev = @('--env-file', '.env.local-dev', '-f', 'docker-compose.local-dev.yml', '-p', 'dental-cad-local-dev')
docker compose @localDev up --detach --wait --no-build --pull never
docker compose @localDev ps
```

Open `http://127.0.0.1:15173`. The proxy serves the UI, API and signed MinIO downloads from this origin. It binds to Windows loopback. The ingress proxy removes its default route at startup and serves as an unprivileged user. The API, workers, PostgreSQL, Redis and MinIO attach only to the internal Docker network. The three data volumes belong to `dental-cad-local-dev`.

The API and workers bind the active backend and AI engine source read-only into their cached images. After editing Python code, restart only the affected development services with `docker compose @localDev restart api worker worker-cpu-seg`. After restarting or recreating the API, wait for it to become healthy and restart `frontend` so the proxy resolves the API container's address.

To serve frontend edits at the same loopback address, build with the installed frontend dependencies and mount the production build in the existing proxy:

```powershell
$env:VITE_API_MODE = 'real'
npm.cmd --prefix frontend run build
docker compose @localDev -f docker-compose.local-frontend.yml up --detach --wait --no-build --pull never
```

Use the frontend override on subsequent Compose starts to keep serving that build. Rebuild after editing frontend source.

Run `npm.cmd --prefix frontend test` for the frontend regressions. For the loopback browser check, set `DENTAL_CHROME` to an installed Chrome executable and run `node frontend/scripts/dimensions-e2e.mjs <intact-case-id> <fragmented-case-id> <screenshot-directory> <new-browser-profile-directory>`. Use test cases with the saved lower FDI 36 labels. The intact case also needs a saved upper scan for the cross-scan ruler check. The browser test changes target and measurement settings in these development cases.

`.env.local-dev` supplies the three separate local credentials. For a fresh workspace, generate it once in the project folder:

```powershell
$names = 'DENTAL_DEV_DB_PASSWORD', 'DENTAL_DEV_MINIO_PASSWORD', 'DENTAL_DEV_JWT_SECRET'
$random = [Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $lines = foreach ($name in $names) {
        $bytes = New-Object byte[] 32
        $random.GetBytes($bytes)
        $name + '=' + [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    }
    New-Item -ItemType File -Path '.env.local-dev' -ErrorAction Stop | Out-Null
    $lines | Set-Content -LiteralPath '.env.local-dev' -Encoding Ascii
} finally {
    $random.Dispose()
}
```

Keep shell variables with those three names unset when running Compose. It gives shell values precedence over the file. Keep the existing local secret file when restarting a stack with initialized volumes.

Segmentation uses the CPU and the read-only `models/epoch=35-step=21104.ckpt` checkpoint. The `worker-cpu-seg` container consumes the application's segmentation queue, which is named `gpu`. The development stack uses local MinIO, a fresh Redis instance and the template report writer. Use the command below to check the dev Redis override key without reading its value:

```powershell
docker compose @localDev exec -T redis redis-cli EXISTS remote_seg:url
```

Use `docker compose @localDev stop` to stop services while keeping all volumes. The original Docker runtime has its own configuration and data. Its physical archives and recovery instructions are in `C:\Users\MEHTAB\Desktop\dental-cad_RUNTIME_BACKUP`.
