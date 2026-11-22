FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY engine.py game_server.py ./
RUN useradd -u 10001 -M appuser
USER 10001
EXPOSE 8765
CMD ["python", "game_server.py"]