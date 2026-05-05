FROM python:3.12-alpine

WORKDIR /app

RUN pip install --no-cache-dir "psycopg[binary]==3.2.3"

COPY app.py /app/app.py

ENV PORT=8080

EXPOSE 8080

CMD ["python", "app.py"]
