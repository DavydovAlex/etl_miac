FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LD_LIBRARY_PATH=/opt/oracle/instantclient_21_9

WORKDIR /app

# Системные пакеты: PostgreSQL (libpq-dev) + Oracle Instant Client (unzip, libaio)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    unzip \
    ca-certificates \
    && (apt-get install -y --no-install-recommends libaio1 || apt-get install -y --no-install-recommends libaio1t64) \
    && (ln -sf /usr/lib/x86_64-linux-gnu/libaio.so.1t64 /usr/lib/x86_64-linux-gnu/libaio.so.1 || true) \
    && rm -rf /var/lib/apt/lists/*

# Распаковка Oracle Instant Client
COPY docker/oracle/instantclient-basiclite-linux.x64-21.9.0.0.0dbru.zip /tmp/ic.zip
RUN mkdir -p /opt/oracle \
    && unzip -q /tmp/ic.zip -d /opt/oracle \
    && rm /tmp/ic.zip \
    && echo /opt/oracle/instantclient_21_9 > /etc/ld.so.conf.d/oracle-instantclient.conf \
    && ldconfig

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY ./app ./app

# Директория для загружаемых файлов, справочников и итоговых .xlsx
RUN mkdir -p /storage/inputs /storage/dictionaries /storage/outputs