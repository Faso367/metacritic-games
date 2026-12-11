# Tapillion

Развертывание изолировано от Stroyzavod. Compose-проект называется `tapillion`, исходники находятся в `/opt/tapillion/current`, SQLite — в `/opt/tapillion/data/catalog.sqlite3`. Внешний Nginx обращается только к Nuxt на `127.0.0.1:12730`. API доступен для проверки на `127.0.0.1:12731`, Firecrawl — на `127.0.0.1:12732`.

## DNS

A-запись для `@` указывает на `179.66.185.177`. Публичный HTTPS включён, сертификат Let's Encrypt действует до 10 марта 2027 года и обновляется штатным заданием Certbot.

## Запуск

Файл `/opt/tapillion/deploy.env` содержит отдельный пароль Firecrawl PostgreSQL и должен иметь режим 600. Модели находятся в `/opt/tapillion/models`, Linux llama.cpp — в `/opt/tapillion/llama`.

Если исходящая сеть сервера не достигает Metacritic или YouTube, задайте `SOURCE_PROXY` для Firecrawl и `YOUTUBE_PROXY` для воркера. При необходимости используются `SOURCE_PROXY_USERNAME` и `SOURCE_PROXY_PASSWORD`. Пустые значения означают прямое подключение.

## Временный выход через Mac

Сейчас `SOURCE_PROXY` и `YOUTUBE_PROXY` указывают на `http://host.docker.internal:11081`. На Mac LaunchAgent `com.tapillion.egress` поддерживает reverse SSH SOCKS-туннель `127.0.0.1:11080` на сервере. Отдельный SSH-пользователь `tapillion-tunnel` имеет ключ с `permitlisten` только для этого адреса, без shell и PTY.

Privoxy работает под `tapillion-egress-proxy.service` и слушает только `172.17.0.1:11081`. Он преобразует HTTP CONNECT из Docker в SOCKS через Mac. Наружные SOCKS/HTTP-порты не публикуются.

Проверка с Mac:

```sh
launchctl print gui/$(id -u)/com.tapillion.egress
```

Проверка на сервере:

```sh
systemctl status tapillion-egress-proxy
```

Стенд зависит от включённого Mac и его сети. После сна или потери соединения SSH перезапускается автоматически. Для автономной эксплуатации proxy можно перенести на внешний VPS, изменив только `deploy.env`.

```sh
docker compose --env-file /opt/tapillion/deploy.env -f /opt/tapillion/current/deploy/tapillion/compose.yaml up -d --build
```

Nginx-файлы устанавливаются как новые `tapillion-*` конфиги. Перед `systemctl reload nginx` обязателен `nginx -t`. Изменение `POST /api/runs` защищено Basic Auth и `limit_req`, публичный каталог остаётся доступным.

Для контроля соседнего сайта после изменений:

```sh
curl -fsS -o /dev/null -w '%{http_code}\n' https://stroyzavod.com/
```

Ожидается HTTP 200.

Повторное включение HTTPS после изменения DNS выполняется из root-сессии:

```sh
bash /opt/tapillion/current/deploy/tapillion/enable-https.sh
```
