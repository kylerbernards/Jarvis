FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY ultron ./ultron
RUN pip install --no-cache-dir .
ENV ULTRON_DATA_DIR=/data PORT=8000
VOLUME ["/data"]
EXPOSE 8000
CMD ["ultron-server"]
