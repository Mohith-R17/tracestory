FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY migrations ./migrations
COPY alembic.ini ./
RUN useradd --create-home tracestory
USER tracestory
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
