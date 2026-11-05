FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# O sistema roda sem privilégios de administrador dentro do contêiner.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/staticfiles /dados/arquivos \
    && chown -R app:app /app/staticfiles /dados \
    && chmod +x /app/deploy/iniciar.sh /app/deploy/agendador.sh
USER app

EXPOSE 8000
CMD ["/app/deploy/iniciar.sh"]
