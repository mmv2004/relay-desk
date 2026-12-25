FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py index.html ./
RUN useradd -u 10001 -m demo && chown -R demo:demo /app
USER demo
EXPOSE 8011
CMD ["uvicorn", "app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8011"]
