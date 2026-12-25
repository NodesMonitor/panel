#!/usr/bin/env bash
# The panel embeds trusted bundle digests when preparing this script.
set +x
set -euo pipefail
umask 077
endpoint=$1
case $(uname -m) in
  x86_64) arch=amd64; digest=@AMD64@ ;;
  aarch64|arm64) arch=arm64; digest=@ARM64@ ;;
  *) echo 'Нужна архитектура AMD64 или ARM64.' >&2; exit 1 ;;
esac
[[ -n $digest ]] || { echo 'На панели нет комплекта для этой архитектуры.' >&2; exit 1; }
cd "$(dirname "$0")"
curl -qfsS --connect-timeout 15 --max-time 300 --retry 2 @TLS@ "https://$endpoint/install/agent-$arch.tar.gz" -o bundle.tar.gz </dev/null
echo "$digest  bundle.tar.gz" | sha256sum --check --status || { echo 'Неверная контрольная сумма комплекта.' >&2; exit 1; }
mkdir bundle
tar -xzf bundle.tar.gz -C bundle --no-same-owner
case ${2:-} in
  --rotate) exec bash bundle/install.sh "$endpoint" --rotate ;;
  --enable-updates) exec bash bundle/install.sh "$endpoint" --enable-updates "${3:?}" ;;
  --upgrade-apps) exec bash bundle/install.sh "$endpoint" --upgrade-apps "${3:?}" ;;
  --remove) exec bash bundle/install.sh "$endpoint" --remove "${3:?}" ;;
esac
if [[ -t 0 ]]; then
  read -rsp 'Одноразовый токен: ' token
  echo
  exec bash bundle/install.sh "$endpoint" --stdin <<<"$token"
fi
exec bash bundle/install.sh "$endpoint" --stdin
