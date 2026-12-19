#!/usr/bin/env bash
# One disposable Linux Docker host, no production data or blockchain connection.
set -euo pipefail
id=BTCPayServer.Plugins.Triangles
fixture="$(cd "$(dirname "$0")" && pwd)/tri-fixture.py"
mode=${1:-clean}
case "$mode" in clean|upgrade) ;; *) exit 2 ;; esac
work=$(mktemp -d)
name=tri-check-$$
pg=$name-pg
node=$name-node
cleanup() {
  docker rm -fv "$name" "$pg" "$node" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null 2>&1 || true
  rm -rf -- "$work" 2>/dev/null || true
}
trap cleanup EXIT
cd "$work"
mkdir plugins
fetch() {
  local build=$1 sha=$2
  curl -fsSL --retry 3 -o "$id.btcpay" "https://btcpaypluginbuilder.blob.core.windows.net/artifacts/cryptographic-triangles/$build/$id.btcpay"
  echo "$sha  $id.btcpay" | sha256sum -c -
  unzip -tq "$id.btcpay"
  unzip -p "$id.btcpay" "$id.dll" >expected.dll
  test -s expected.dll
}
candidate() {
  version=0.2.2
  fetch 2 5ba9073710e17eae3d5ea9daa4aa9bbe7389b60175f17d7efcc004a8b8f293c6
}
options=()
if [[ $mode == upgrade ]]; then
  version=0.2.1
  fetch 1 c723448b817648733c5fb1fa4e23fc756b331b232178ed11424021ea0a77abd9
  options=(-e BTCPAY_TRI_DAEMON_URI=http://node:32413/ -e BTCPAY_TRI_DAEMON_USERNAME=fixture -e BTCPAY_TRI_DAEMON_PASSWORD=fixture)
else
  candidate
fi
docker network create --internal "$name"
docker run -d --network "$name" --name "$pg" -e POSTGRES_USER=btcpay -e POSTGRES_PASSWORD=fixture -e POSTGRES_DB=btcpay postgres:16-alpine
for i in {1..45}; do
  if docker exec "$pg" pg_isready -h 127.0.0.1 -U btcpay; then break; fi
  sleep 1
done
docker pull btcpayserver/btcpayserver:2.5.0
docker pull curlimages/curl:8.12.1
if [[ $mode == upgrade ]]; then
  docker run -d --network "$name" --network-alias node --name "$node" \
    -v "$fixture:/fixture.py:ro" python:3.12-alpine python -u /fixture.py node
fi
client() {
  docker exec "$node" python -u /fixture.py "$1" || {
    docker logs "$node" | tail -20
    docker logs "$name" 2>&1 | grep -Ei 'TRI|fail:|exception' | tail -20
    return 1
  }
}
install_package() {
  cp "$id.btcpay" plugins/
  printf 'install:%s\n' "$id" >plugins/commands
}
check_boot() {
  local started
  started=$(docker inspect -f '{{.State.StartedAt}}' "$name")
  for i in {1..65}; do
    if docker run --rm --network "$name" curlimages/curl:8.12.1 -fsS --max-time 3 -o /dev/null -w "%{http_code}" "http://$name:8080/" >status 2>/dev/null; then
      if grep -Eq '^[23][0-9]{2}$' status; then break; fi
    fi
    sleep 2
  done
  docker logs --since "$started" "$name" >log 2>&1
  grep -Ei "Running plugin|TRI payments|exception|fail:|error:" log | head -30 || true
  echo "HTTP $(cat status)"
  grep -F "Running plugin $id - $version" log
  if [[ $mode == clean ]]; then
    grep -F 'TRI payments are disabled' log
  else
    grep -F 'TRI node configured' log
  fi
  grep -Eq '^[23][0-9]{2}$' status
  test ! -f plugins/commands
  docker cp "$name:/plugins/$id/$id.dll" - | tar -xO >installed.dll
  cmp expected.dll installed.dll
  echo 'HTTP responded and installed DLL matched.'
}
install_package
docker run -d --name "$name" --network "$name" --network-alias hosttri "${options[@]}" -v "$work/plugins:/plugins" \
  -e BTCPAY_NODEFAULTCHAIN=true -e BTCPAY_CHAINS="" -e BTCPAY_BIND=0.0.0.0:8080 \
  -e BTCPAY_PLUGINDIR=/plugins -e BTCPAY_NETWORK=regtest -e BTCPAY_DATADIR=/datadir \
  -e "BTCPAY_POSTGRES=Host=$pg;Port=5432;Database=btcpay;Username=btcpay;Password=fixture" \
  btcpayserver/btcpayserver:2.5.0
check_boot
if [[ $mode == upgrade ]]; then
  client before
  docker stop "$name"
  candidate
  install_package
  docker start "$name"
  check_boot
  client after
  docker restart "$name"
  check_boot
  client verify
  exit 0
fi
docker restart "$name"
check_boot
docker stop "$name"
install_package
docker start "$name"
check_boot
