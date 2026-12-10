# The build context is the repository root (compose.yml: build.context "."), so the image
# needs pyproject.toml, uv.lock, README.md, LICENSE and src/ — .dockerignore prunes the rest.
# The image is linux/amd64 only: Chrome for Linux ships as an amd64 .deb, so compose.yml
# pins the platform and Docker Desktop runs it through Rosetta on Apple Silicon.

# Versions are literal FROM lines so that Dependabot can update them.
FROM ghcr.io/astral-sh/uv:0.12.24 AS uv
FROM python:3.14-slim-bookworm AS base

# --- builder: the venv from the lock file, then the project itself -------------------------
FROM base AS builder
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY --from=uv /uv /uvx /bin/
WORKDIR /app

# README.md and LICENSE are part of the wheel metadata (readme, license-files in pyproject).
COPY pyproject.toml uv.lock README.md LICENSE ./
# --all-extras, not --extra cli --extra logs: the template's value is the whole escalation
# ladder in one image, so a project whose sources meet challenges escalates without a
# rebuild. The cost is the heavy wheels (curl-cffi, Patchright, Nodriver — roughly 50 MB);
# drop to the two extras the CLI needs to halve the layer. --no-dev keeps the test and lint
# toolchain out.
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project --no-dev --all-extras
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --all-extras

# --- runner: the venv plus Chrome for the browser transports ------------------------------
FROM base AS runner

# wget downloads the .deb; the rest is the library baseline of google-chrome-stable.
# Installing the .deb afterwards lets apt resolve the rest of Chrome's dependency closure
# from the same command, and --no-install-recommends keeps the Recommended extras
# (libu2f-udev and friends) out — a scraping browser never touches a hardware security key.
RUN apt-get update && apt-get install -y --no-install-recommends wget ca-certificates \
      fonts-liberation libnss3 libnspr4 libatk-bridge2.0-0 libgtk-3-0 libx11-xcb1 \
      libxcomposite1 libxdamage1 libxrandr2 libgbm1 libasound2 \
    && wget -q https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
    && apt-get install -y --no-install-recommends ./google-chrome-stable_current_amd64.deb \
    && rm google-chrome-stable_current_amd64.deb \
    && rm -rf /var/lib/apt/lists/*

# 1000 is the usual first user of a Linux host, so the mounted directories are writable.
# compose.yml can run another id (APP_UID), hence the home that any user may write to:
# Chrome and the browser profiles live there.
RUN groupadd --gid 1000 app && useradd --uid 1000 --gid app --create-home appuser \
    && chmod 1777 /home/appuser

COPY --from=builder --chown=appuser:app /app /app

ENV HOME=/home/appuser PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER appuser
WORKDIR /app

# The CLI is the entry point, so `docker compose run webscraper <args>` reaches the app:
# a bare run executes the demo scrape (the CLI's default command), and any subcommand or
# flag (sources, run --verbose) is appended after it.
ENTRYPOINT ["python", "-m", "app"]
