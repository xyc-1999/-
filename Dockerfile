FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY prototype/api/app ./app
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8900"]
