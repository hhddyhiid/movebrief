FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PORT=8812 HOST=0.0.0.0
EXPOSE 8812
CMD ["gunicorn", "-w", "2", "-b", "0.0.0.0:8812", "--timeout", "150", "app:app"]
