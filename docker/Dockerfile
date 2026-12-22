# Source-pinned candidate, not a production-certified release.
FROM ubuntu:22.04@sha256:f8094bc50f643efc04935a4bc01e4050c7e117cfaefc6653c8215aa876f7762f AS build
ARG DEBIAN_FRONTEND=noninteractive
ARG BUILD_JOBS=4
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git build-essential cmake ninja-build pkg-config autoconf automake libtool \
    libboost-all-dev libssl-dev libdb++-dev libleveldb-dev libevent-dev zlib1g-dev \
    libsnappy-dev liblz4-dev libzstd-dev libsqlite3-dev libbz2-dev liblzma-dev libgflags-dev \
    libminiupnpc-dev python3 curl && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init && git remote add origin https://github.com/SamiAhmed7777/triangles_v5.git && \
    git fetch --depth=1 origin dd4e10fc6dd3c60dd7f25d9ca3b0ef451b4b078c && \
    git checkout --detach FETCH_HEAD && \
    test "$(git rev-parse HEAD)" = dd4e10fc6dd3c60dd7f25d9ca3b0ef451b4b078c && \
    git submodule update --init --recursive && \
    test "$(grep -Fc 'READWRITE(this->nType)' src/addressindex.h)" = 3
RUN JOBS="$BUILD_JOBS" bash scripts/ci/build-rocksdb.sh && \
    git init -q /tmp/rocksdb-notices && \
    git -C /tmp/rocksdb-notices fetch --depth=1 https://github.com/facebook/rocksdb.git 4595a5e95ae8525c42e172a054435782b3479c57 && \
    git -C /tmp/rocksdb-notices checkout -q --detach FETCH_HEAD && \
    test "$(git -C /tmp/rocksdb-notices rev-parse HEAD)" = 4595a5e95ae8525c42e172a054435782b3479c57 && \
    mkdir -p /out/licenses/rocksdb /out/provenance && \
    git -C /tmp/rocksdb-notices rev-parse HEAD > /out/provenance/rocksdb-commit.txt && \
    find /tmp/rocksdb-notices -maxdepth 1 -type f \( -name 'LICENSE*' -o -name 'COPYING*' \) -exec cp {} /out/licenses/rocksdb/ \; && \
    test -n "$(ls -A /out/licenses/rocksdb)" && rm -rf /tmp/rocksdb-notices
RUN cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_QT=OFF \
    -DBUILD_DAEMON=ON -DBUILD_CLI=ON -DBUILD_TESTS=OFF -DUSE_UPNP=OFF \
    -DUSE_I2P_EMBEDDED=OFF
RUN NPROC="$BUILD_JOBS" LIBEVENT_DIR=/usr OPENSSL_DIR=/usr ZLIB_DIR=/usr bash src/tor/build-libtor.sh && \
    cmake --build build --target trianglesd triangles-cli -j"$BUILD_JOBS"
# Bundle exactly the shared libraries resolved by the completed build;
# leave the base image's glibc and loader in place.
RUN mkdir -p /out/bin /out/lib /out/licenses && \
    cp build/bin/trianglesd build/bin/triangles-cli /out/bin/ && \
    cp COPYING /out/licenses/TRI-COPYING && \
    mkdir -p /out/provenance /out/licenses/ubuntu-build && \
    git rev-parse HEAD > /out/provenance/classic-commit.txt && \
    git submodule status --recursive > /out/provenance/classic-submodules.txt && \
    ! grep -q '^[^ ]' /out/provenance/classic-submodules.txt && \
    dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' | sort > /out/provenance/build-packages.tsv && \
    cp src/tor/tor-src/LICENSE /out/licenses/TOR-LICENSE && \
    cp src/secp256k1/COPYING /out/licenses/SECP256K1-COPYING && \
    find /usr/share/doc -mindepth 2 -maxdepth 2 -name copyright -type f -exec cp --parents {} /out/licenses/ubuntu-build/ \; && \
    ldd /out/bin/trianglesd /out/bin/triangles-cli > /tmp/linked && \
    ! grep -q 'not found' /tmp/linked && \
    cp /tmp/linked /out/provenance/build-ldd.txt && \
    awk '/=> \// {print $3}' /tmp/linked | sort -u | while read -r lib; do \
      case "$(basename "$lib")" in libc.so.*|libm.so.*|libpthread.so.*|libdl.so.*|librt.so.*|ld-linux*) ;; \
      *) cp -L "$lib" /out/lib/ ;; esac; \
    done
FROM ubuntu:22.04@sha256:f8094bc50f643efc04935a4bc01e4050c7e117cfaefc6653c8215aa876f7762f
LABEL org.opencontainers.image.source="https://github.com/SamiAhmed7777/triangles_v5" \
      org.opencontainers.image.revision="dd4e10fc6dd3c60dd7f25d9ca3b0ef451b4b078c" \
      org.opencontainers.image.description="Cryptographic Triangles daemon candidate for isolated BTCPay evaluation"
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && \
    rm -rf /var/lib/apt/lists/* && groupadd -g 10001 triangles && \
    useradd -u 10001 -g 10001 -d /data -M triangles && install -d -m 0700 -o triangles -g triangles /data
COPY --from=build /out/ /opt/tri/
ENV LD_LIBRARY_PATH=/opt/tri/lib PATH="/opt/tri/bin:$PATH" HOME=/data
RUN ldd /opt/tri/bin/trianglesd /opt/tri/bin/triangles-cli > /tmp/linked && \
    ! grep -q 'not found' /tmp/linked && \
    cp /tmp/linked /opt/tri/provenance/runtime-ldd.txt && rm /tmp/linked && \
    dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' | sort > /opt/tri/provenance/runtime-packages.tsv && \
    (cd /opt/tri; find bin lib -type f -print0 | sort -z | xargs -0 sha256sum > provenance/binaries.sha256)
USER 10001:10001
VOLUME ["/data"]
EXPOSE 19112
ENTRYPOINT ["trianglesd","-datadir=/data","-daemon=0","-printtoconsole"]
CMD ["-help"]
