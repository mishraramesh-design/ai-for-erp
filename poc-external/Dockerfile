FROM python:3.12-slim
WORKDIR /app
COPY server.py .
VOLUME /data
EXPOSE 8090
CMD ["python", "-u", "server.py"]
