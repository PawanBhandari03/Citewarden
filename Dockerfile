# Optional route. The README's Python route is the main one.
#   docker build -t citewarden .
#   docker run --rm -p 8765:8765 --env-file .env citewarden          # dashboard (mock model if no keys)
#   docker run --rm citewarden citewarden run --mock --offline        # one offline run
FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY citewarden.toml ./
COPY fixtures ./fixtures
COPY demo ./demo
COPY tests ./tests
# the demo library is seeded when the server first starts (and a fresh public server then runs once by itself)
EXPOSE 8765
# Uses Gemini/Groq when their keys are set, the mock model otherwise. $PORT is set by hosts like Render.
CMD ["sh", "-c", "citewarden serve --host 0.0.0.0 --port ${PORT:-8765}"]
