FROM python:3.12-slim

# rsync (transfer) + ffmpeg/ffprobe (embedded-subtitle detection) are shelled out to
RUN apt-get update && apt-get install -y --no-install-recommends \
        rsync ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY backend ./backend
COPY gunicorn.conf.py .

EXPOSE 5000
CMD ["gunicorn", "-c", "gunicorn.conf.py", "backend.app:app"]