#!/usr/bin/env bash
# One disposable Linux Docker host, no production data or blockchain connection.
set -euo pipefail
id=BTCPayServer.Plugins.Triangles
work=$(mktemp -d)
name=tri-check-$$
pg=$name-pg
cleanup() {
  docker rm -fv "$name" "$pg" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null 2>&1 || true
  rm -rf -- "$work" 2>/dev/null || true
}
trap cleanup EXIT
cd "$work"
mkdir plugins
curl -fsSL --retry 3 -o "$id.btcpay" "https://btcpaypluginbuilder.blob.core.windows.net/artifacts/cryptographic-triangles/1/$id.btcpay"
echo "c723448b817648733c5fb1fa4e23fc756b331b232178ed11424021ea0a77abd9  $id.btcpay" | sha256sum -c -
unzip -tq "$id.btcpay"
unzip -p "$id.btcpay" "$id.dll" >expected.dll
test -s expected.dll
docker network create --internal "$name"
docker run -d --network "$name" --name "$pg" -e POSTGRES_USER=btcpay -e POSTGRES_PASSWORD=fixture -e POSTGRES_DB=btcpay postgres:16-alpine
for i in {1..45}; do
  if docker exec "$pg" pg_isready -h 127.0.0.1 -U btcpay; then break; fi
  sleep 1
done
docker pull btcpayserver/btcpayserver:2.5.0
docker pull curlimages/curl:8.12.1
install_package() {
  cp "$id.btcpay" plugins/
  printf 'install:%s\n' "$id" >plugins/commands
}
check_boot() {
  local started
  started=$(docker inspect -f '{{.State.StartedAt}}' "$name")
  for i in {1..65}; do
    if docker run --rm --network "$name" curlimages/curl:8.12.1 -fsS --max-time 3 -o /dev/null -w "%{http_code}" "http://$name:8080/" >status 2>/dev/null; then
      if grep -Eq '^[23][0-9]{2}; then break; fi
    fi
    sleep 2
  done
  docker logs --since "$started" "$name" >log 2>&1
  grep -Ei "Running plugin|TRI payments|exception|fail:|error:" log | head -30 || true
  cat status
  grep -F "Running plugin $id - 0.2.1" log
  grep -F 'TRI payments are disabled' log
  grep -q '2.5.0' info.json
  test ! -f plugins/commands
  cmp expected.dll "plugins/$id/$id.dll"
  echo 'Server healthy, exact DLL loaded, missing RPC keeps payments disabled.'
}
install_package
docker run -d --name "$name" --network "$name" -v "$work/plugins:/plugins" \
  -e BTCPAY_NODEFAULTCHAIN=true -e BTCPAY_CHAINS="" -e BTCPAY_BIND=0.0.0.0:8080 \
  -e BTCPAY_PLUGINDIR=/plugins -e BTCPAY_NETWORK=regtest -e BTCPAY_DATADIR=/datadir \
  -e "BTCPAY_POSTGRES=Host=$pg;Port=5432;Database=btcpay;Username=btcpay;Password=fixture" \
  btcpayserver/btcpayserver:2.5.0
check_boot
docker stop "$name"
install_package
docker start "$name"
check_boot
 status; then break; fi
    fi
    sleep 2
  done
  docker logs "$name" >log 2>&1
  grep -F "Running plugin $id - 0.2.1" log
  grep -F 'TRI payments are disabled' log
  grep -Eq '^[23][0-9]{2}
  test ! -f plugins/commands
  cmp expected.dll "plugins/$id/$id.dll"
  echo 'Server healthy, exact DLL loaded, missing RPC keeps payments disabled.'
}
install_package
docker run -d --name "$name" --network "$name" -v "$work/plugins:/plugins" \
  -e BTCPAY_NODEFAULTCHAIN=true -e BTCPAY_CHAINS="" -e BTCPAY_BIND=0.0.0.0:8080 \
  -e BTCPAY_PLUGINDIR=/plugins -e BTCPAY_NETWORK=regtest -e BTCPAY_DATADIR=/datadir \
  -e "BTCPAY_POSTGRES=Host=$pg;Port=5432;Database=btcpay;Username=btcpay;Password=fixture" \
  btcpayserver/btcpayserver:2.5.0
check_boot
docker stop "$name"
install_package
docker start "$name"
check_boot
 status
  test ! -f plugins/commands
  cmp expected.dll "plugins/$id/$id.dll"
  echo 'Server healthy, exact DLL loaded, missing RPC keeps payments disabled.'
}
install_package
docker run -d --name "$name" --network "$name" -v "$work/plugins:/plugins" \
  -e BTCPAY_NODEFAULTCHAIN=true -e BTCPAY_CHAINS="" -e BTCPAY_BIND=0.0.0.0:8080 \
  -e BTCPAY_PLUGINDIR=/plugins -e BTCPAY_NETWORK=regtest -e BTCPAY_DATADIR=/datadir \
  -e "BTCPAY_POSTGRES=Host=$pg;Port=5432;Database=btcpay;Username=btcpay;Password=fixture" \
  btcpayserver/btcpayserver:2.5.0
check_boot
docker stop "$name"
install_package
docker start "$name"
check_boot
