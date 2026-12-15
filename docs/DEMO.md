# Start and demonstrate the local POC

Everything runs on this PC. The project folder is `C:\Users\MEHTAB\Desktop\dental-cad\dental-cad-poc`. Start Docker Desktop first.

## Start

```powershell
$stack = @('--env-file','.env.local-dev','--env-file','.env.local-gpu','-f','docker-compose.local-dev.yml','-f','docker-compose.local-frontend.yml','-f','docker-compose.local-gpu.yml','-p','dental-cad-local-dev')
docker compose @stack up --detach --wait --no-build --pull never
docker compose @stack ps
```

Reports use the template writer (about 7 s); the local AI model is not started (decided 2026-12-15). Ollama, its image and the qwen2.5:3b files were deleted on 2026-12-15 (a copy remains in the final backup `dental-cad_FINAL_POC_BACKUP\v1.0_2026-12-15\models\ollama`). To bring the AI back, restore that folder to `models/ollama`, reload the pinned image (download needs approval), then add `-f docker-compose.local-report.yml` (`docs/LOCAL_AI_REPORT.md`).

GPU segmentation (optional): start the Kaggle or Colab notebook, then run `docker compose -p dental-cad-local-dev exec worker-cpu-seg python -m app.scripts.remote_seg set-url <tunnel address>` (`docs/KAGGLE_GPU.md`). Without a GPU, leave out `--env-file .env.local-gpu` and `-f docker-compose.local-gpu.yml` for CPU segmentation (about 30 min per scan).

If the UI shows mock data, rebuild with `$env:VITE_API_MODE='real'; npm.cmd --prefix frontend run build`, then restart `frontend`. Stop with `docker compose @stack stop` (volumes kept).

## Demo (about 15 min using saved cases; a new segmentation takes minutes on the GPU, about 30 min on the CPU)

1. Open `http://127.0.0.1:15173` and sign in with the local seeded account.
2. Cases list: open case 1004 (fresh public scan) or 1001/1003 (saved).
3. Segment step: 17-class colour view, FDI numbering, confidence; note 36/37 missing in 1004.
4. Select tooth 34 (1004) or 36 (1001/1003). Show the gum line, margin (edit a point), contacts, insertion direction and undercut.
5. Dimensions: overlays, switch full region / largest component, warnings, values in native units (units unconfirmed).
6. Report: generate it (template, a few seconds). Point out statuses, reasons and the disclaimer. Download the PDF and JSON.
7. Export: tooth STL and the analysis zip; show the `units` note in `metadata.json`.
8. Optional: upload a new de-identified scan to show the job flow (CPU segmentation about 30 min).

Evidence for each step: `docs/POC_VALIDATION.md`. Limits to state: `docs/AS_BUILT.md` §7.
