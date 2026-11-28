# Optional route. The README's Python route is the main one.
#   docker build -t citewarden .
#   docker run --rm -p 8765:8765 --env-file .env citewarden          # dashboard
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
RUN citewarden seed
EXPOSE 8765
CMD ["citewarden", "serve", "--mock", "--host", "0.0.0.0", "--port", "8765"]
