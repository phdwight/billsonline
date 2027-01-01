FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy requirements first for better caching. All runtime dependencies ship
# manylinux wheels (amd64/arm64), so no compiler toolchain is needed.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Release builds pass the version CI just tagged; it replaces the repository's
# VERSION file, which is only the base for local development.
ARG APP_VERSION=""
RUN if [ -n "$APP_VERSION" ]; then printf '%s\n' "$APP_VERSION" > VERSION; fi

# Create non-root user for security; pre-create the instance dir so a fresh
# volume mounted there is writable by appuser
RUN useradd --create-home --shell /bin/bash appuser && \
    mkdir -p /app/instance && \
    chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=4)" || exit 1

# Run with uvicorn
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
