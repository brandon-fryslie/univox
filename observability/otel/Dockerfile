# The upstream collector image is distroless: no shell, no curl, and no writable
# directory. That makes every in-container healthcheck impossible, which in turn
# strands any service that waits on `condition: service_healthy` here.
#
# The collector is a static Go binary, so lifting it onto alpine keeps the exact
# same collector while providing a probe tool. Keep the version in both FROM lines
# identical — they are one fact, and a skew here silently ships a different build.
FROM otel/opentelemetry-collector-contrib:0.110.0 AS upstream

FROM alpine:3.20
RUN apk add --no-cache curl ca-certificates

COPY --from=upstream /otelcol-contrib /otelcol-contrib

# Copy our custom routing configuration into the image
COPY otel-collector-config.yaml /etc/otelcol/config.yaml

# Expose ports for documentation
EXPOSE 4317 8889

ENTRYPOINT ["/otelcol-contrib"]
CMD ["--config", "/etc/otelcol/config.yaml"]
