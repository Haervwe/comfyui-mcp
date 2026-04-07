FROM python:3.12-slim

WORKDIR /app

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Copy project files
COPY pyproject.toml uv.lock* ./
COPY src/ src/

# Install dependencies
RUN uv venv && uv pip install -e .

# Create data directory
RUN mkdir -p /app/data

# Default environment
ENV HOST=0.0.0.0
ENV PORT=4206
ENV DATA_DIR=/app/data
ENV COMFYUI_URL=http://comfyui:8188

EXPOSE 4206

VOLUME ["/app/data"]

CMD ["uv", "run", "comfyui-mcp"]
