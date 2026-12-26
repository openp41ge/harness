# The demo tool server's image, published by .github/workflows/demo.yml to ghcr.io/openp41ge/harness-demo
# and pulled by the harness by its digest. It stands alone, as a business's own would: nothing from the
# harness is in it.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
LABEL org.opencontainers.image.source=https://github.com/openp41ge/harness \
      org.opencontainers.image.description="The openp41ge harness's demo tool server (demo/)." \
      org.opencontainers.image.licenses=MIT
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.lock
COPY server.py ./
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 65534:65534
CMD ["python", "/app/server.py"]
