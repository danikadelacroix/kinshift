# One image: the API, the worker inside it, and the built web app (spec 003, 3.4).

# Stage 1: build the web app into a folder of static files.
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# Stage 2: the Python app, with the built site copied in.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

# Dependencies first, so a code change does not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
COPY scripts/start.sh ./scripts/start.sh
RUN uv sync --frozen --no-dev
COPY --from=web /web/out ./web/out

ENV PATH="/app/.venv/bin:$PATH" KINSHIFT_WEB_DIR=/app/web/out PORT=8080
# Not root: nothing here needs it.
RUN useradd --system kinshift
USER kinshift
EXPOSE 8080
CMD ["./scripts/start.sh"]
