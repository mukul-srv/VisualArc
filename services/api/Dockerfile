# API image. DWG uploads are converted with LibreDWG's dwg2dxf, built from the pinned GNU release (any architecture).
# Build from the repo root: docker build -f services/api/Dockerfile .
FROM python:3.12-slim-bookworm AS libredwg
ARG LIBREDWG=0.15
ARG SHA256=0be320387464f1ef272cd0fdfe89ef3cebe2f9e01de53371a98e4baf6e7784ac
RUN apt-get update && apt-get install -y --no-install-recommends build-essential pkg-config curl xz-utils ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL --proto '=https' --proto-redir '=https' -o src.tar.xz https://ftp.gnu.org/gnu/libredwg/libredwg-${LIBREDWG}.tar.xz \
 && echo "${SHA256}  src.tar.xz" | sha256sum -c - \
 && tar xf src.tar.xz && cd libredwg-${LIBREDWG} \
 && ./configure --prefix=/opt/libredwg --disable-bindings --disable-shared --disable-werror \
 && make -j"$(nproc)" && make install

FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.11@sha256:77280f2f771df71f90786c314fe1bbc1e023feac652969bbf139c280babf2eb7 /uv /usr/local/bin/uv
COPY --from=libredwg /opt/libredwg/bin/dwg2dxf /usr/local/bin/dwg2dxf
RUN dwg2dxf --version
ENV DWG2DXF_PATH=/usr/local/bin/dwg2dxf
# the code finds the repo root four folders above api/, so keep the repo layout
WORKDIR /repo/services/api
COPY services/api/pyproject.toml services/api/uv.lock services/api/README.md ./
COPY services/api/src ./src
COPY services/api/alembic.ini ./
COPY services/api/alembic ./alembic
COPY services/api/data ./data
RUN uv sync --frozen --no-dev # NOSONAR root project is editable (uv_build), --no-build cannot apply; deps are wheel-only
RUN useradd --system --no-create-home app && mkdir -p /repo/var && chown -R app /repo/services/api /repo/var
USER app
EXPOSE 8000
ENV PATH="/repo/services/api/.venv/bin:$PATH"
# one worker: jobs, bakes and rate limits are in-process; no access log: it would print share and bake tokens in query strings
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
