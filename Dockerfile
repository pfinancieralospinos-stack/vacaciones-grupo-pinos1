FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir gunicorn==23.0.0 tzdata
COPY app.py wsgi.py backup.py ./
ENV PORT=8000 PYTHONUNBUFFERED=1 DB_PATH=/var/data/vacaciones.db COOKIE_SECURE=1
CMD ["sh","-c","exec gunicorn --workers 1 --threads 4 --timeout 60 --bind 0.0.0.0:${PORT} wsgi:application"]
