# The panel's page, built with Tailwind, DaisyUI and Lit. Packages come only from the lockfile (exact
# versions, checked against its hashes) and none of their install scripts run. Only the built files
# go on: Node and npm never reach the image that runs, and the page fetches nothing from elsewhere.
FROM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS ui
WORKDIR /ui
COPY harness/panel/ui/package.json harness/panel/ui/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY harness/panel/ui/index.html ./
COPY harness/panel/ui/src ./src
COPY harness/panel/ui/test ./test
RUN npm test && npm run build

# One image for the manager, the panel and agents; each runs a different module.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY harness ./harness
COPY --from=ui /ui/dist ./harness/panel/static
# The harness's own policies, which setup applies (deploy/submit.sh): here only for the tests.
COPY policies ./policies
COPY tests ./tests
# The demo's tool server, which the tests start (the demo itself is pushed as a business's config is: demo/).
COPY demo/toolserver/server.py ./demo/toolserver/server.py
# The compatibility package's schemas and shared cases, which the tests check the harness agrees with.
COPY packages/harness-compat-test-utils/schemas ./packages/harness-compat-test-utils/schemas
COPY packages/harness-compat-test-utils/cases ./packages/harness-compat-test-utils/cases
COPY pyproject.toml ./
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 65534:65534
