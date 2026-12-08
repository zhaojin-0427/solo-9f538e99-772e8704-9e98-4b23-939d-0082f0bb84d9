FROM python:3.12-slim

WORKDIR /srv/app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY run.py .

ENV DB_PATH=/data/app.db \
    PORT=8000
RUN mkdir -p /data
VOLUME ["/data"]

EXPOSE 8000
CMD ["python", "run.py"]
