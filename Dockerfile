FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home ot && mkdir -p /data /files && chown ot:ot /data /files
COPY --chown=ot:ot app.py /app/
COPY --chown=ot:ot templates /app/templates
COPY --chown=ot:ot static /app/static
USER ot
EXPOSE 8080
CMD ["gunicorn","--bind","0.0.0.0:8080","--workers","2","--threads","4","--timeout","600","--access-logfile","-","app:app"]
