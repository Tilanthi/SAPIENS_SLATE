# SLATE on Cloudflare Containers — linux/amd64 image
# Builds from this repo (Tilanthi/SAPIENS_SLATE) itself — The Beast's version
# of SLATE with fixes applied in-tree. Base upstream: Tilanthi/SLATE @ 1ff86bf.
FROM python:3.10-slim

# 3.10-slim matches the interpreter SLATE was smoke-tested on (2026-07-24,
# 24/24 core tests). Upstream requirements.txt pins target Python 3.14 and
# fail on older interpreters — we install UNPINNED (verified resolution works).

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        git ca-certificates curl patch \
    && rm -rf /var/lib/apt/lists/*

# --- Litestream (SQLite -> R2 streaming replication) ---
ARG LITESTREAM_VERSION=v0.3.13
RUN curl -fsSL "https://github.com/benbjohnson/litestream/releases/download/${LITESTREAM_VERSION}/litestream-${LITESTREAM_VERSION}-linux-amd64.tar.gz" \
    | tar -xz -C /usr/local/bin litestream \
    && litestream version

# --- SLATE source: this repo (SAPIENS_SLATE) itself ---
# Build context = repo root (see wrangler.jsonc image_build_context).
# The Callable-import + host/port patches are ALREADY APPLIED in-tree here,
# so no clone/patch step is needed (deploy/cloudflare/container/patches/ is
# kept only as reference vs pristine upstream 1ff86bf).
COPY . /app/SLATE

WORKDIR /app/SLATE

# --- Trim image: analysis artifacts not imported by slate_core (~400 MB) ---
# strvimarvin (360 MB) verified NOT imported by any slate_core module.
RUN rm -rf .git strvimarvin reports docs User_Manual \
        *.pdf *.png *.tex youtube_transcript_*.txt

# --- Move any repo-committed SQLite seeds aside; entrypoint decides:
#     R2 replica (restore) > seed copy > let SLATE create fresh.
RUN mkdir -p /app/seed-dbs \
    && find slate_core -maxdepth 1 -name "*.db" -exec mv {} /app/seed-dbs/ \;

# --- Python deps (unpinned resolve — verified on 3.10: numpy 2.2.x,
#     pandas 2.3.x, fastapi 0.139.x, scikit-learn 1.7.x, pyarrow 25.x) ---
COPY deploy/cloudflare/container/requirements-container.txt /tmp/requirements-container.txt
RUN pip install --no-cache-dir -r /tmp/requirements-container.txt

COPY deploy/cloudflare/container/litestream.yml /etc/litestream.yml
COPY deploy/cloudflare/container/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Container listens on 8788 (Worker's defaultPort). Bind 0.0.0.0 inside the VM;
# the ONLY route in is through the Worker (which enforces the bearer token).
ENV SLATE_HOST=0.0.0.0 \
    SLATE_PORT=8788

EXPOSE 8788
ENTRYPOINT ["/entrypoint.sh"]
