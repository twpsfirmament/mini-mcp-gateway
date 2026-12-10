FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

COPY main.py backend_manager.py router.py rbac.py observability.py config.yaml ./
COPY servers/ ./servers/

ENV GATEWAY_HOST=0.0.0.0 \
    GATEWAY_PORT=8000
EXPOSE 8000

# Run python directly so the gateway is PID 1 and receives SIGTERM.
CMD [".venv/bin/python", "main.py"]
