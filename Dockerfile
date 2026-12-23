FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev && useradd --create-home app && mkdir /data && chown app /data
USER app
ENV DATALENS_DATA=/data
EXPOSE 8000
# Listening on all interfaces requires DATALENS_TOKEN; the server refuses to start without it.
CMD ["/app/.venv/bin/datalens", "--host", "0.0.0.0"]
