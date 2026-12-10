FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py k8s_manager.py metrics.py ./
COPY templates/ templates/
COPY static/ static/
RUN useradd -u 10001 -M appuser
USER 10001
EXPOSE 8000
CMD ["python", "main.py"]