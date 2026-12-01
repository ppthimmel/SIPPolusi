FROM prom/pushgateway:v1.11.4
# Holds the last push of each Data Worker cycle (src/data_worker/metrics_push.py) in memory. On Cloud Run it has no
# minimum instance: Prometheus scrapes it every 15 s, which keeps one instance warm (scripts/gcp/deploy.sh pushgateway).
EXPOSE 9091
ENTRYPOINT ["/bin/sh", "-c", "exec /bin/pushgateway --web.listen-address=:${PORT:-9091}"]
