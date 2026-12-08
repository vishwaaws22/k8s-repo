# SwiftPay web: a static page, and /api/ proxied to the payments API Service.
# nginx-unprivileged runs as uid 101 on port 8080 (no root needed).
FROM nginxinc/nginx-unprivileged:1.30.6-alpine
ENV API_UPSTREAM=payments-api:8080
COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY html/ /usr/share/nginx/html/
EXPOSE 8080
