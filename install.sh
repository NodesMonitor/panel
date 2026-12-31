#!/usr/bin/env bash
# Bootstrap a standalone installation. Execute only after the complete function definitions.
set -euo pipefail
umask 077
root=/opt/nodemonitor-panel
mode=public
upgrade=0
cleanup_only=0
low_memory=0
public_key=
work=
container_id=

fail() { echo "$*" >&2; exit 1; }
select_profile() {
  local total available
  read -r total available < <(awk '
    /^MemTotal:/ {total=$2}
    /^MemAvailable:/ {available=$2}
    END {printf "%.0f %.0f\n", total, available}
  ' "${1:-/proc/meminfo}")
  if ((low_memory || total <= 2*1024*1024 || available < 1024*1024)); then
    low_memory=1
    export COMPOSE_PARALLEL_LIMIT=1
    echo "Экономный режим. ОЗУ: $((total/1024)) МиБ, доступно $((available/1024)) МиБ."
  fi
}
cleanup() {
  if [[ -n $container_id ]]; then docker rm "$container_id" >/dev/null || true; fi
  if [[ $work == /opt/.nodemonitor-panel.* ]]; then rm -rf -- "$work"; fi
}
fetch() {
  local repo=$1 commit=$2 checksum=$3
  echo "Загрузка $repo ($commit)"
  curl -qfsS --proto '=https' --connect-timeout 15 --max-time 180 --retry 2 \
    "https://codeload.github.com/nodesmonitor/$repo/tar.gz/$commit" -o "$work/$repo.tar.gz"
  echo "$checksum  $work/$repo.tar.gz" | sha256sum --check --status || fail "Не совпала контрольная сумма $repo"
  mkdir "$work/$repo"
  (umask 022; tar --no-same-owner --strip-components=1 -xzf "$work/$repo.tar.gz" -C "$work/$repo")
}
enable_docker() {
  systemctl enable --now docker.service
  docker compose version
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
  enable_docker
}
backup_service() {
  local unit=nodemonitor-backups.service
  if [[ -f $root/scripts/$unit ]]; then
    install -m 0644 "$root/scripts/$unit" "/etc/systemd/system/$unit"
    systemctl daemon-reload
    systemctl enable "$unit"
    systemctl restart "$unit"
  fi
}
deploy() {
  cd "$root"
  docker compose config --quiet
  docker compose up -d --wait --wait-timeout 240
  docker compose exec -T nginx nginx -t
  backup_service
  if grep -qx PANEL_HOST=localhost .env; then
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
      --update) upgrade=1 ;;
      --cleanup) upgrade=1; cleanup_only=1 ;;
      --local) mode=local ;;
      --low-memory) low_memory=1 ;;
      --public-key) shift; public_key=$(realpath "${1:?Укажите release.pub}") ;;
      *) fail "Неизвестный параметр $1" ;;
    esac
    shift
  done
  exec 9>/run/nodemonitor-panel-install.lock
  flock -n 9 || fail 'Установка уже выполняется.'
  select_profile
  if ((upgrade)); then
    python3 -c 'import sys; sys.exit(sys.version_info < (3,10))' || fail 'Для обновления нужен Python 3.10+.'
    [[ -f $root/.installed && ! -L $root ]] || fail 'Штатная установка не найдена.'
    [[ -z $public_key ]] || fail 'При обновлении сохраняется действующий ключ.'
    if grep -qx PANEL_HOST=localhost "$root/.env"; then mode=local; fi
    enable_docker
  elif [[ -f $root/.installed && ! -L $root ]]; then
    echo 'Используется установленная панель. Настройки и данные сохранены.'
    enable_docker
    deploy
    return
  fi
  if ((!upgrade)); then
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
  fi
  mkdir -p /opt
  work=$(mktemp -d /opt/.nodemonitor-panel.XXXXXXXX)
  trap cleanup EXIT
  fetch panel 661d215b6d10be758d56ff52ee18d8027ea67067 765aba50eece23bce8994c641dcc214f24b1952fa4419975e8bed7d97d827a4f
  if ((upgrade)); then
    if ((cleanup_only)); then
      python3 -B "$work/panel/scripts/retention.py" "$root" cleanup
      df -h "$root"
      return
    fi
    python3 -B "$work/panel/scripts/retention.py" "$root" "$low_memory"
  fi
  fetch frontend b19744d583f14041167b7e131a4f0413e423dbd9 fd768b08231057a442af1d4e6d163219b703422cffcfcc91e826678ceae5794c
  fetch backend 1b58c88b35c69b1fe686413ad37523d07839e50a 6c27ccd7d98cc038e8ffad0608eb89ef26fe320bf924c82a927d3e3c8d7584fd
  fetch monitoring a7a144594f4f77c1536ab9752243357b4a5c60d4 68a805894a2338d0b2c1bb36ee218c9e75131418e0b9c81f9850e4655eb544e5
  fetch agent f66a8a8ddbc39054e55e0a0203ce47e15746c4b1 ec85c854468d8bc56822776f95ee4f5db5bbc1f462551a79975b327a7b2edbf2
  cd "$work/panel"
  local name arch version=panel-661d215
  if ((upgrade)); then version+="-$(basename "$work" | sha256sum | cut -c1-10)"; fi
  if ((low_memory)); then
    bash scripts/build-small.sh "$work" "$version"
  else
    for name in frontend backend monitoring; do
      docker build -t "nodemonitor-$name:$version" "$work/$name"
    done
    for arch in amd64 arm64; do
      docker build --target bundle --build-arg BUILDPLATFORM="linux/$native" --build-arg TARGETARCH="$arch" \
        -t "nodemonitor-bundle:$arch-0.5.4" "$work/agent"
      container_id=$(docker create "nodemonitor-bundle:$arch-0.5.4" /agent)
      mkdir "$work/$arch"
      docker cp "$container_id:/." "$work/$arch"
      docker rm "$container_id" >/dev/null
      container_id=
    done
  fi
  local args=(--amd64 "$work/amd64" --arm64 "$work/arm64")
  if ((upgrade)); then
    tar -tzf "$root/install/agent-amd64.tar.gz" >"$work/current-files"
    if grep -Fxq release.pub "$work/current-files"; then
      tar -xOzf "$root/install/agent-amd64.tar.gz" release.pub >"$work/release.pub"
      args+=(--public-key "$work/release.pub")
    fi
    if [[ $mode == local ]]; then args+=(--ca "$root/secrets/tls.crt"); fi
    python3 scripts/prepare-agent.py --secrets "$root/secrets" "${args[@]}"
    python3 scripts/update.py "$root" "$version"
    backup_service
    return
  fi
  if [[ -n $public_key ]]; then args+=(--public-key "$public_key"); fi
  if [[ $mode == public ]]; then
    mkdir secrets
    configure_tls
    printf 'BIND=0.0.0.0\nHTTPS_PORT=443\nAGENT_PORT=443\nPANEL_HOST=%s\nAGENT_HOST=%s\n' "$panel" "$agent" >.env
  else
    cp compose.loopback.yml docker-compose.override.yml
    printf 'BIND=127.0.0.1\nHTTPS_PORT=8443\nAGENT_PORT=8443\nPANEL_HOST=localhost\nAGENT_HOST=agent.nodemonitor.test\n' >.env
    args+=(--ca secrets/tls.crt)
  fi
  for name in frontend backend monitoring; do
    printf '%s_IMAGE=nodemonitor-%s:%s\n' "${name^^}" "$name" "$version" >>.env
  done
  python3 scripts/init-local.py
  python3 scripts/prepare-agent.py "${args[@]}"
  docker compose config --quiet
  touch .installed
  mv -T "$work/panel" "$root"
  deploy
}
main "$@" </dev/null
