FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY reaper.py ./
RUN useradd -u 10001 -M appuser
USER 10001
CMD ["python", "reaper.py"]