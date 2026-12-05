FROM python:3.13.7-slim
WORKDIR /app
COPY src ./src
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
RUN useradd --create-home runner && mkdir out && chown runner out
USER runner
CMD ["python", "-m", "pms.webapp"]
