# Use the official stable OpenTelemetry core image
FROM otel/opentelemetry-collector-contrib:0.110.0

# Copy our custom routing configuration into the image
COPY otel-collector-config.yaml /etc/otelcol/config.yaml

# Expose ports for documentation
EXPOSE 4317 8889

# Start the collector with our config
#CMD ["--config", "/etc/otelcol/config.yaml"]
