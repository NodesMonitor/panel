#!/usr/bin/env bash
# Only run against the verified source archives unpacked by install.sh.
set -euo pipefail
work=${1:?Missing staging directory}
version=${2:?Missing image version}
out=$work/compiled
mkdir "$out"
if [[ $(docker info --format '{{.MemoryLimit}} {{.CPUCfsQuota}}') != 'true true' ]]; then
  echo 'Docker не поддерживает ограничения памяти или CPU. Проверьте cgroups на VPS.' >&2
  exit 1
fi

# docker build does not enforce the same limits with BuildKit and the legacy
# builder. Run the compilers in ordinary, short-lived containers instead.
limited() {
  docker run --rm --init -i --cpus=0.65 --memory=384m --memory-swap=384m \
    --security-opt=no-new-privileges "$@"
}

echo 'Экономная сборка. Для Node.js и Go выделено по 384 МиБ и 65% одного ядра, этапы идут по очереди.'
echo '[1/5] Веб-интерфейс'
mkdir "$out/web"
limited -v "$work/frontend:/src:ro" -v "$out/web:/result" \
  -e NODE_OPTIONS=--max-old-space-size=240 -e RAYON_NUM_THREADS=1 \
  -e GOMAXPROCS=1 -e UV_THREADPOOL_SIZE=1 node:24-alpine sh -es <<'NODE'
mkdir /app
cd /app
cp -R /src/. .
npm ci --no-fund --no-audit
npm run build
cp -R dist /result/
cp nginx.conf /result/
NODE
docker build -t "nodemonitor-frontend:$version" -f - "$out/web" <<'WEB'
FROM nginx:1.30.8-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY dist /usr/share/nginx/html
WEB

echo '[2/5] Управляющий API'
docker build -t "nodemonitor-backend:$version" "$work/backend"

# One process at a time. Share the temporary module and build caches between
# Monitoring and the two bundles, then let --rm discard them with the container.
limited -v "$work/monitoring:/src/monitoring:ro" -v "$work/agent:/src/agent:ro" \
  -v "$out:/result" -e CGO_ENABLED=0 -e GOMAXPROCS=1 -e GOMEMLIMIT=190MiB \
  -e GOFLAGS=-p=1 golang:1.27.4-alpine sh -es <<'GO'
echo '[3/5] Monitoring'
start=$(date +%s)
while sleep 20; do
  echo "Сборка Go продолжается, прошло $(( $(date +%s) - start )) с."
done &
progress=$!
trap 'kill "$progress" 2>/dev/null || true' EXIT
cd /src/monitoring
mkdir /result/monitoring
# The Redis client's generated methods are particularly costly to inline.
go build -trimpath -gcflags='github.com/redis/go-redis/v9=-l -dwarf=false' \
  -o /result/monitoring/monitor .
cd /src/agent
step=4
for arch in amd64 arm64; do
  echo "[$step/5] Agent и Helper ($arch)"
  dest=/result/$arch
  mkdir "$dest"
  GOARCH=$arch go build -trimpath -o "$dest/" ./cmd/agent ./cmd/helper
  cp -R deploy/. "$dest/"
  (cd "$dest" && sha256sum agent helper Dockerfile docker-compose.yml \
    nodemonitor-helper.service nodemonitor-update.service nodemonitor-application.service > SHA256SUMS)
  step=$((step+1))
done
GO
docker build -t "nodemonitor-monitoring:$version" -f - "$out/monitoring" <<'MONITOR'
FROM alpine:3.23
COPY monitor /usr/bin/monitor
USER 65532
ENTRYPOINT ["/usr/bin/monitor"]
MONITOR
for arch in amd64 arm64; do mv "$out/$arch" "$work/$arch"; done
