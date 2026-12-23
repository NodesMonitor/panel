#!/usr/bin/env bash
# Bootstrap a standalone installation. Execute only after the complete function definitions.
set -euo pipefail
umask 077
root=/opt/nodemonitor-panel
mode=public
public_key=
work=
container_id=

fail() { echo "$*" >&2; exit 1; }
cleanup() {
  if [[ -n $container_id ]]; then docker rm "$container_id" >/dev/null || true; fi
  if [[ $work == /opt/.nodemonitor-panel.* ]]; then rm -rf -- "$work"; fi
}
fetch() {
  local repo=$1 commit=$2 checksum=$3
  echo "Загрузка $repo ($commit)"
  curl -qfsS --proto '=https' --connect-timeout 15 --max-time 180 --retry 2 \
    "https://codeload.github.com/NodesMonitor/$repo/tar.gz/$commit" -o "$work/$repo.tar.gz"
  echo "$checksum  $work/$repo.tar.gz" | sha256sum --check --status || fail "Не совпала контрольная сумма $repo"
  mkdir "$work/$repo"
  (umask 022; tar --no-same-owner --strip-components=1 -xzf "$work/$repo.tar.gz" -C "$work/$repo")
}
dependencies() {
  local packages=(ca-certificates curl openssl python3)
  if [[ $mode == public ]]; then packages+=(certbot); fi
  if ! command -v docker >/dev/null; then
    packages+=(docker.io)
    if apt-cache show docker-cli 2>/dev/null | grep '^Package: docker-cli$' >/dev/null; then packages+=(docker-cli); fi
  fi
  if ! docker compose version >/dev/null 2>&1; then
    if [[ $ID == ubuntu ]]; then
      packages+=(docker-compose-v2)
    elif apt-cache show docker-compose 2>/dev/null | grep '^Version: 2\.' >/dev/null; then
      packages+=(docker-compose)
    else
      fail 'Установите Docker Compose v2 и повторите команду.'
    fi
  fi
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${packages[@]}"
  systemctl start docker
  docker compose version
}
deploy() {
  cd "$root"
  docker compose config --quiet
  docker compose up -d --wait --wait-timeout 240
  docker compose exec -T nginx nginx -t
  if [[ -f docker-compose.override.yml ]]; then
    echo 'Локальная панель доступна на http://127.0.0.1:8080'
  else
    echo "Панель доступна на https://$(sed -n 's/^PANEL_HOST=//p' .env)"
  fi
  echo "Логин admin. Первый пароль можно посмотреть командой sudo cat $root/secrets/admin"
}
domain() {
  [[ ${#1} -le 253 && $1 =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]] || fail 'Введите доменное имя без протокола и порта.'
  getent ahosts "$1" >/dev/null || fail "Проверьте DNS для $1"
}
configure_tls() {
  local live=/etc/letsencrypt/live/nodemonitor-panel
  certbot certonly --standalone --non-interactive --agree-tos --email "$email" \
    --cert-name nodemonitor-panel --keep-until-expiring -d "$panel" -d "$agent"
  install -m 0600 "$live/fullchain.pem" secrets/tls.crt
  install -m 0600 "$live/privkey.pem" secrets/tls.key
  local hook=/etc/letsencrypt/renewal-hooks/deploy/nodemonitor-panel
  install -d /etc/letsencrypt/renewal-hooks/deploy
  cat >"$hook" <<'HOOK'
#!/bin/sh
set -eu
[ "$RENEWED_LINEAGE" = /etc/letsencrypt/live/nodemonitor-panel ] || exit 0
cd /opt/nodemonitor-panel
# Retain the inodes bind-mounted into Nginx.
cat "$RENEWED_LINEAGE/fullchain.pem" > secrets/tls.crt
cat "$RENEWED_LINEAGE/privkey.pem" > secrets/tls.key
docker compose exec -T nginx nginx -t
docker compose exec -T nginx nginx -s reload
HOOK
  chmod 0700 "$hook"
  systemctl enable --now certbot.timer
}

main() {
  [[ $EUID == 0 && -d /run/systemd/system ]] || fail 'Нужны root и systemd.'
  source /etc/os-release
  [[ $ID == debian || $ID == ubuntu ]] || fail 'Нужна Debian или Ubuntu.'
  local native
  case $(uname -m) in x86_64) native=amd64 ;; aarch64) native=arm64 ;; *) fail 'Нужна AMD64 или ARM64.' ;; esac
  while (($#)); do
    case $1 in
      --local) mode=local ;;
      --public-key) shift; public_key=$(realpath "${1:?Укажите release.pub}") ;;
      *) fail "Неизвестный параметр $1" ;;
    esac
    shift
  done
  exec 9>/run/nodemonitor-panel-install.lock
  flock -n 9 || fail 'Установка уже выполняется.'
  if [[ -f $root/.installed && ! -L $root ]]; then
    echo 'Используется установленная панель. Настройки и данные сохранены.'
    deploy
    return
  fi
  [[ ! -e $root && ! -L $root ]] || fail "Каталог $root занят. Проверьте его содержимое."
  local panel=localhost agent=agent.nodemonitor.test email consent
  if [[ $mode == public ]]; then
    read -rp 'Домен панели: ' panel </dev/tty
    read -rp 'Домен агентов: ' agent </dev/tty
    read -rp 'Email для сертификата: ' email </dev/tty
    domain "$panel"; domain "$agent"
    [[ $panel != "$agent" && $email == ?*@?*.* ]] || fail 'Нужны два разных домена и действующий email.'
    read -rp "Принять условия Let's Encrypt (https://letsencrypt.org/repository/) и запросить сертификат? [y/N] " consent </dev/tty
    [[ $consent == [yY] ]] || fail 'Выпуск сертификата отменён.'
  fi
  apt-get update -qq
  dependencies
  [[ -z $(docker ps -aq --filter label=com.docker.compose.project=nodemonitor) ]] || fail 'Обнаружена другая панель NodeMonitor.'
  for volume in nodemonitor_pg nodemonitor_cache; do
    if docker volume inspect "$volume" >/dev/null 2>&1; then
      fail "Обнаружен существующий том $volume. Сначала восстановите настройки и секреты панели."
    fi
  done
  python3 - "$mode" <<'PY'
import socket
import sys
local = sys.argv[1] == "local"
for port in ((8080, 8443) if local else (80, 443)):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1" if local else "0.0.0.0", port))
        except OSError:
            sys.exit(f"Порт {port} занят или недоступен. Установка остановлена.")
PY
  mkdir -p /opt
  work=$(mktemp -d /opt/.nodemonitor-panel.XXXXXXXX)
  trap cleanup EXIT
  fetch panel de26e35f0f2484ad167f0fea2621634fe43824df 8caa6b2304f6464303eb13471bb712c723adf55d3e5de01ed95320ecc080cba8
  fetch frontend bc14f62fae89e76c7dfb6ecdcfd8c797c86a7a56 616825ddcfd825ff4b3d47e0599be3c02bf80ebe40530c5164707612c06d8994
  fetch backend 9ea5b1074fd660e6a7f0731a027b9f5bc63d8cbd 9a963f1659d59a5a2344269aba91828eb03aec4f2108ec96b9a8bf179d226c76
  fetch monitoring cb5293a2f026071a70ecf328957247051ccfa186 71e6c164dd060b906d63fed2a912b583756958d1f2d3a0eecb17e926434b7cf9
  fetch agent 6480ae2f4bae5aea74705b044c9c8b5ec6746d67 ef24d705ba325b2cdfd0fb14463a8308826303007e5401d58eaf153bc281aa6f
  cd "$work/panel"
  local name arch
  for name in frontend backend monitoring; do
    docker build -t "nodemonitor-$name:panel-de26e35" "$work/$name"
  done
  for arch in amd64 arm64; do
    docker build --target bundle --build-arg BUILDPLATFORM="linux/$native" --build-arg TARGETARCH="$arch" \
      -t "nodemonitor-bundle:$arch-0.4.1" "$work/agent"
    container_id=$(docker create "nodemonitor-bundle:$arch-0.4.1" /agent)
    mkdir "$work/$arch"
    docker cp "$container_id:/." "$work/$arch"
    docker rm "$container_id" >/dev/null
    container_id=
  done
  local args=(--amd64 "$work/amd64" --arm64 "$work/arm64")
  if [[ -n $public_key ]]; then args+=(--public-key "$public_key"); fi
  if [[ $mode == public ]]; then
    mkdir secrets
    configure_tls
    printf 'BIND=0.0.0.0\nHTTPS_PORT=443\nAGENT_PORT=443\nPANEL_HOST=%s\nAGENT_HOST=%s\n' "$panel" "$agent" >.env
  else
    sed '/^  backend:/,$d' compose.local.yml >docker-compose.override.yml
    printf 'BIND=127.0.0.1\nHTTPS_PORT=8443\nAGENT_PORT=8443\nPANEL_HOST=localhost\nAGENT_HOST=agent.nodemonitor.test\n' >.env
    args+=(--ca secrets/tls.crt)
  fi
  printf 'FRONTEND_IMAGE=nodemonitor-frontend:panel-de26e35\nBACKEND_IMAGE=nodemonitor-backend:panel-de26e35\nMONITORING_IMAGE=nodemonitor-monitoring:panel-de26e35\n' >>.env
  python3 scripts/init-local.py
  python3 scripts/prepare-agent.py "${args[@]}"
  docker compose config --quiet
  touch .installed
  mv -T "$work/panel" "$root"
  deploy
}
main "$@" </dev/null
