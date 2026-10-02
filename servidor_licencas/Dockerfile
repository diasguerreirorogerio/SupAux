# Imagem do servidor de licenças (site + painel + pagamento). Contexto = raiz do projeto:
#   docker build -f servidor_licencas/Dockerfile -t supaux-licencas .
# Só leva o que o servidor usa (sem Qt, LangChain nem o app de bandeja).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY servidor_licencas/requirements.txt servidor_licencas/requirements.txt
RUN pip install --no-cache-dir -r servidor_licencas/requirements.txt

COPY core/__init__.py core/license.py core/license_key.py core/
COPY servidor_licencas servidor_licencas
COPY site site
COPY docs/manual docs/manual

RUN useradd --system --uid 10001 supaux && mkdir /dados && chown supaux /dados
USER supaux

ENV LICENCAS_BANCO=/dados/licencas.db \
    LICENCAS_HOST=0.0.0.0 \
    LICENCAS_PORTA=8080 \
    LICENCAS_PASTA_SITE=/app/site
VOLUME /dados
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/saude', timeout=4).status == 200 else 1)"

CMD ["python", "-m", "servidor_licencas"]
