#!/usr/bin/env bash
set -euo pipefail

certbot certonly --webroot -w /var/www/tapillion-acme -d tapillion.com --non-interactive --keep-until-expiring

install -m 644 /opt/tapillion/current/deploy/tapillion/nginx-limit.conf /etc/nginx/conf.d/tapillion-limit.conf
install -m 644 /opt/tapillion/current/deploy/tapillion/nginx-https.conf /etc/nginx/sites-available/tapillion-https.conf
ln -sfn /etc/nginx/sites-available/tapillion-https.conf /etc/nginx/sites-enabled/tapillion-https.conf

nginx -t
systemctl reload nginx

curl -fsS -o /dev/null https://stroyzavod.com/
curl -fsS -o /dev/null https://tapillion.com/
