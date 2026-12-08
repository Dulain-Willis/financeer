# The financeer image. No secrets go in here: Plaid keys come from the
# environment file at run time (see compose.yaml), and .dockerignore keeps
# that file, the data folder and screenshots out of the build.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Dependencies first, so changing the app's code does not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY financeer ./financeer
RUN uv sync --locked --no-dev

# Inside the container the app listens on all interfaces and keeps its
# database (and backups) in /data, the folder compose mounts from the host.
ENV PATH="/app/.venv/bin:$PATH" \
    FINANCEER_HOST=0.0.0.0 \
    FINANCEER_PORT=8000 \
    FINANCEER_DATA_DIR=/data

RUN mkdir /data && chown 1000:1000 /data
USER 1000:1000

EXPOSE 8000
CMD ["financeer"]
