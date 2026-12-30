#!/usr/bin/env bash
# Additional pull request checks. Use disposable CI runners with no deployment secrets.
set -euo pipefail
export DJANGO_SETTINGS_MODULE=config.settings
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 POLARS_MAX_THREADS=2
uv lock --check
uv run --frozen pytest -q --cov=src --cov-report=term-missing
uvx --from bandit==1.8.6 bandit -q -r src --exclude '*/migrations/*,*/tests/*,*/integration/test_*' -lll --confidence-level high
uv run --frozen --with playwright==1.56.0 playwright install --with-deps chromium
npm install --prefix "$RUNNER_TEMP/accessibility" --ignore-scripts --no-audit --no-fund axe-core@4.10.3
export AXE_PATH="$RUNNER_TEMP/accessibility/node_modules/axe-core/axe.min.js"
export SCREENSHOTS="$RUNNER_TEMP/visuals"
mkdir -p "$SCREENSHOTS"
uv run --frozen --with playwright==1.56.0 python scripts/browser_gate.py
# The staging probe starts only isolated databases, migrations and the web process.
# It runs a worker check without sending mail or polling providers.
python scripts/check_release.py --image-id-file "$RUNNER_TEMP/release-image"
image=$(cat "$RUNNER_TEMP/release-image")
archive="$RUNNER_TEMP/analysis"
mkdir -p "$archive"
docker save "$image" --output "$archive/image.tar"
scanner=${TRIVY_IMAGE:-aquasec/trivy:0.65.0}
# Give the scanner read-only inputs, never the Docker daemon socket or repository credentials.
scan() {
    docker run --rm -v "$PWD:/source:ro" -v "$archive:/image:ro" -v "$RUNNER_TEMP/trivy:/root/.cache/trivy" "$scanner" "$@"
}
scan image --input /image/image.tar --format cyclonedx --quiet > "$RUNNER_TEMP/sports.cdx.json"
scan fs --skip-dirs .git --skip-dirs .venv --skip-dirs bazel-out --skip-dirs bazel-bin \
    --scanners vuln,secret --severity HIGH,CRITICAL --exit-code 1 /source
scan image --input /image/image.tar --scanners vuln,secret --severity HIGH,CRITICAL --exit-code 1
