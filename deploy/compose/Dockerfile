FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
WORKDIR /app
# Local text recognition for images and scanned PDF pages (ADR-0040). INSTALL_OCR=false
# builds without it (OCR steps are then skipped as `unavailable`), e.g. where the Debian
# mirror is out of reach.
ARG INSTALL_OCR=true
RUN if [ "$INSTALL_OCR" = "true" ]; then \
      apt-get update \
      && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng \
      && rm -rf /var/lib/apt/lists/*; \
    fi
COPY --from=ghcr.io/astral-sh/uv:0.12.19@sha256:04d046b13e60d6bcec73cbc5e1cad25d680dea90c8573340950a0ac2d1aef424 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
COPY apps/api apps/api
RUN uv sync --frozen --no-dev --no-editable
RUN useradd --system --uid 10001 bag
RUN mkdir -p /data/storage && chown bag /data/storage
USER bag
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "bag.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
