FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
RUN useradd -m appuser
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY timemachine ./timemachine
COPY demo ./demo
USER appuser
EXPOSE 9000
CMD ["uvicorn", "timemachine.main:app", "--host", "0.0.0.0", "--port", "9000"]
