FROM python:3.12-slim
WORKDIR /app
COPY store.json .
COPY shop_pages shop_pages
COPY shop_server shop_server
COPY web web
ENV VASTRA_PRODUCTION=1 VASTRA_TRUST_PROXY=1 VASTRA_DATA_DIR=/data PORT=8030
RUN useradd --system app && mkdir /data && chown app /data
USER app
EXPOSE 8030
CMD ["python", "-m", "shop_server.server", "--host", "0.0.0.0"]
