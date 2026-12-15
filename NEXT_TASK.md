# Next task

The POC is closed (Phase 7.1, 2026-12-15): Phases 4 to 7 approved, final backup v1.0 verified. After closure: Ollama removed (template reports only); optional Kaggle/Colab GPU segmentation via `docker-compose.local-gpu.yml`. Do not start new work before approval.

## Candidate follow-ups (not started, need approval)

0. Phase 6.2 findings (need approval): decide whether to evaluate case 1004 against its Poseidon3D ground truth (evaluation only, slot-to-FDI crosswalk unconfirmed) to explain the missed 36/37; consider warning in the UI when the chosen target is not segmented. Independent scans now: 1001, 1003, 1004. Optional: live check with declared units on a disposable case; investigate why the segment step's gum line toggle shows no length. Frontend rebuilds must set `VITE_API_MODE=real`.

1. Anatomical accuracy: obtain physical reference measurements (caliper values or a labelled reference scan) with a verified scan scale, then score them with the same MAE / RMSE / % error tables (`docs/MEASUREMENT_VALIDATION.md`).
2. Add more independent saved scans; cases 1002 and 1003 appear to be the same scan.
3. Phase 4 follow-up (frozen, needs approval): prompt tuning to raise the AI section rate; licence decision for commercial use.
4. Optional (skipped in 7.1): render `docs/diagrams/*.mmd` to images (for example with Mermaid Live or mermaid-cli, if approved) and replace the outdated PNGs in the FYP report. Demo steps: `docs/DEMO.md`; as-built reference: `docs/AS_BUILT.md`.

## How to run the tests

```bash
docker run --rm --network none -e PYTHONPATH=/deps:/srv/backend:/srv/ai_engine -e PYTHONDONTWRITEBYTECODE=1 \
  -e JWT_SECRET=test-secret-of-at-least-32-bytes-long \
  -v "<project>/backend:/srv/backend:ro" -v "<project>/ai_engine:/srv/ai_engine:ro" \
  -v "<project>/samples/.phase4/deps:/deps:ro" -w /srv/backend dental-cad-poc-worker:latest \
  python -m pytest -q -p no:cacheprovider tests/test_report.py tests/test_report_narrative.py
# Dimension accuracy: same image, -w /srv/ai_engine, tests/test_dimension_accuracy.py tests/test_dimensions.py
# All backend suites (Phase 6.1): image dental-cad-poc-test:phase6 (samples/.phase6/Dockerfile.test), a throwaway
# postgres:16 (POSTGRES_USER=dental, POSTGRES_DB=dental_cad_test, conftest's test password) on an --internal network,
# TEST_DATABASE_URL pointing at it, SAMPLE_SCAN=/fixtures/lower/original.stl, DENTAL_DIMENSIONS_FIXTURE_DIR=/fixtures,
# mounts backend, ai_engine, kaggle (read-only) and samples/.phase6/fixtures:/fixtures:ro.
```

(From Git Bash on Windows, prefix with `MSYS_NO_PATHCONV=1`.)
