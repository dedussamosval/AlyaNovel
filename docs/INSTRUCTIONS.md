# AlyaNovel — инструкции

<a href="#1-админ-панель">1. Админ-панель</a><br>
<a href="#2-развёртывание-сайта-на-домене-и-vps">2. Развертывание сайта</a>

## 1. Админ-панель

Что делать:
- Войти под логином и паролем админа.
- Не передавать логин/пароль другим.
- Работать только по HTTPS.

### Создать том

```bash
В админ-панели:
1. Открыть раздел "Новый том"
2. Выбрать тип: Ранобэ или Манга
3. Указать номер и название
4. Нажать "Создать том"
```

Добавить / заменить главу

```bash
1. Выбрать том
2. Выбрать тип главы: глава / пролог / эпилог / экстра
3. Для главы и экстра указать номер
4. Для пролога и эпилога номер не нужен
5. Ввести название главы
6. Для ранобэ вставить текст главы
7. Для манги загрузить страницы (.jpg, .png, .webp)
8. Нажать "Сохранить главу"
```
Важно:

- Повторная загрузка главы с теми же томом, типом и номером заменяет её.
- Удаление тома удаляет все его главы и файлы.
- Удаление главы удаляет только эту главу.

Настройки админа
```bash
В админ-панели:
1. Открыть "Настройки"
2. Ввести текущий пароль
3. Заполнить новый логин / новый пароль, если нужно
4. Сохранить
5. Выйти после работы
```
Требование: новый пароль минимум 12 символов.

---
## 2. Развёртывание сайта на домене и VPS

**На случай если решите сами начать управлять сайтом и сервером**

Внимание, много действий. Если у вас другой домен - поменяйте его во всех конфигах ниже

Пример для Ubuntu + Nginx из официального репозитория nginx.org + FastAPI + systemd + Certbot + Fail2ban.

### 1) Подготовить VPS и установить Nginx из официального репозитория

Nginx из репозитория nginx.org обновляется отдельно от пакетов Ubuntu. Ниже подключается **mainline-ветка** — она содержит самую свежую версию Nginx. Если нужна более консервативная ветка, используйте stable-репозиторий вместо mainline.

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl gnupg2 ca-certificates lsb-release ubuntu-keyring certbot python3-certbot-nginx
# установить системные зависимости, Python и Certbot
```

Если Nginx уже установлен из репозитория Ubuntu, сначала сохраните свои конфиги и проверьте, что пакетная замена не удалит нужные файлы. Затем при необходимости удалите старый пакет:

```bash
sudo apt remove -y nginx nginx-common
```

Добавить официальный ключ подписи пакетов:

```bash
curl https://nginx.org/keys/nginx_signing.key | gpg --dearmor | sudo tee /usr/share/keyrings/nginx-archive-keyring.gpg >/dev/null

gpg --dry-run --quiet --no-keyring --import --import-options import-show /usr/share/keyrings/nginx-archive-keyring.gpg
# проверить отпечаток ключа: 573BFD6B3D8FBC641079A6ABABF5BD827BD9BF62
```

Продолжайте только если отпечаток соответствует указанному выше.

Подключить mainline-репозиторий Nginx для Ubuntu:

```bash
echo "deb [signed-by=/usr/share/keyrings/nginx-archive-keyring.gpg] https://nginx.org/packages/mainline/ubuntu $(lsb_release -cs) nginx" | sudo tee /etc/apt/sources.list.d/nginx.list

echo -e "Package: *\nPin: origin nginx.org\nPin: release o=nginx\nPin-Priority: 900\n" | sudo tee /etc/apt/preferences.d/99nginx

sudo apt update
sudo apt install -y nginx
sudo nginx -v
sudo systemctl enable --now nginx
```

Официальная инструкция и список поддерживаемых Ubuntu: https://nginx.org/en/linux_packages.html

Настроить фаервол

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw limit OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

Это запрещает любые подключения к серверу, кроме исходящих а также открывает порты 22 (SSH) 80 (HTTP) и 443 (HTTPS)

```bash
# проверить статус фаервола
sudo ufw status verbose
```


### 2) Создать пользователя и скачать проект

```bash
sudo adduser --system --group --home /opt/alyanovel --shell /usr/sbin/nologin alya
# создать системного пользователя для проекта

sudo -u alya git clone https://github.com/dedussamosval/AlyaNovel.git /opt/alyanovel
# скачать проект в рабочую папку

sudo -u alya python3 -m venv /opt/alyanovel/.venv
# создать виртуальное окружение Python

sudo -u alya /opt/alyanovel/.venv/bin/pip install -r /opt/alyanovel/requirements.txt
# установить зависимости сервера
```

### 3) Настроить переменные окружения

```bash
python3 -c 'import secrets; print(secrets.token_hex(32))'
# сгенерировать SECRET_KEY

sudo -u alya nano /opt/alyanovel/.env
# создать файл .env с настройками проекта
```

Пример `.env`:

```dotenv
SECRET_KEY=ВАШ_СЛУЧАЙНЫЙ_КЛЮЧ
HTTPS_ONLY=1
PUBLIC_URL=https://alyanovel.ru
APK_PATH=/opt/alyanovel/server/storage/download
DB_PATH=/opt/alyanovel/server/alyanovel.db
STORAGE_DIR=/opt/alyanovel/server/storage/chapters
FCM_SERVICE_ACCOUNT=/opt/alyanovel/server/storage/firebase-secret.json
```

```bash
sudo chmod 600 /opt/alyanovel/.env
# ограничить доступ к файлу с секретами
```

### 4) Создать администратора

```bash
cd /opt/alyanovel
sudo -u alya env DB_PATH=/opt/alyanovel/server/alyanovel.db STORAGE_DIR=/opt/alyanovel/server/storage/chapters /opt/alyanovel/.venv/bin/python -m server.db create-admin admin
# создать первого админа с логином admin
```

В процессе команда попросит ввести пароль. Используйте пароль минимум 12 символов.

### 5) Запустить FastAPI как systemd-сервис

```bash
sudo nano /etc/systemd/system/alyanovel.service
```

Содержимое файла:

```ini
[Unit]
Description=AlyaNovel FastAPI server
After=network.target

[Service]
User=alya
Group=alya
WorkingDirectory=/opt/alyanovel
EnvironmentFile=/opt/alyanovel/.env
ExecStart=/opt/alyanovel/.venv/bin/uvicorn server.main:app --proxy-headers --forwarded-allow-ips 127.0.0.1 --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5

# защита процесса
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
ProtectClock=true
ProtectHostname=true
ProtectProc=invisible
ProcSubset=pid
RestrictNamespaces=true
RestrictRealtime=true
RestrictSUIDSGID=true
LockPersonality=true
MemoryDenyWriteExecute=false
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM
CapabilityBoundingSet=
AmbientCapabilities=
PrivateTmp=true
# если сервер не может что то читать/писать, править следующую строку (через пробел)
ReadWritePaths=/opt/alyanovel/ 
UMask=0027


[Install]
WantedBy=multi-user.target
```

FastAPI слушает только `127.0.0.1`, потому что внешние подключения принимает Nginx.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now alyanovel
sudo systemctl status alyanovel
# если что то пошло не так, проверьте с помощью команды
sudo journalctl -u alyanovel -n 100 --no-pager
```

При желании добавьте в `ExecStart` аргумент `--log-config uvicorn_logger.yaml`
Это включит логи в директории /logs

### 6) Настроить глобальный Nginx

Основной файл:

```bash
sudo nano /etc/nginx/nginx.conf
```

Внутри `http { ... }` используйте настройки ниже. Если в файле уже есть директивы `include`, не добавляйте их повторно. `map`, `limit_req_zone` и `limit_conn_zone` должны находиться именно в контексте `http`, а не внутри `server`.

```nginx
http {

    sendfile on;
    tcp_nopush on;
    types_hash_max_size 2048;
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    server_tokens off;


    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers on;


    limit_req_zone  $binary_remote_addr zone=perip:10m rate=10r/s;
    limit_req_status 429;
    limit_conn_status 429;
    limit_conn_zone $binary_remote_addr zone=connperip:10m;


    access_log /var/log/nginx/access.log;


    gzip on;
    gzip_vary on;
    gzip_proxied any;
    gzip_comp_level 5;
    gzip_types text/plain text/css application/json application/javascript text/xml application/xml application/xml+rss text/javascript image/svg+xml;


    # отбрасывание ботов-сканеров
    map $uri $junk {
        default 0;
        ~*(^|/)\.(?!well-known) 1;
        ~*\.(php|asp|aspx|jsp|cgi|sql|bak|old|txt)$ 1;
        ~*^/(wp-|wordpress|xmlrpc|phpmyadmin|pma|vendor/|cgi-bin|actuator|boaform|HNAP1|owa|ecp|solr|manager/html|server-status|console|telescope|_profiler) 1;
    }

    map $junk $loggable {
        1 0;
        0 1;
    }

    ##
    # Virtual Host Configs
    ##

    include /etc/nginx/conf.d/*.conf;
    include /etc/nginx/sites-enabled/*;
}
```

Пояснение: этот блок заменяет или дополняет соответствующий `http`-блок в существующем `nginx.conf`. **Не вставляйте второй `http {}` в файл, где он уже есть.**

### 7) Настроить виртуальный хост AlyaNovel

Создать файл без расширения:

```bash
sudo nano /etc/nginx/sites-available/alyanovel
```

**Первый запуск выполняется без SSL-директив**, потому что сертификаты ещё не существуют. Временно вставьте в файл только HTTP-блок:

```nginx
server {
    listen 80;
    server_name alyanovel.ru www.alyanovel.ru;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Включите сайт, проверьте конфигурацию и получите сертификат:

```bash
sudo ln -s /etc/nginx/sites-available/alyanovel /etc/nginx/sites-enabled/alyanovel
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d alyanovel.ru -d www.alyanovel.ru
```

После успешного получения сертификата замените временный конфиг итоговым примером ниже. Certbot может автоматически изменять файл: не перезаписывайте его изменения вслепую, проверьте SSL-директивы и HTTP-редирект.


```nginx
upstream backend {
    server 127.0.0.1:8000;
    keepalive 32;
}

server {
    server_name alyanovel.ru www.alyanovel.ru;
    client_max_body_size 1m;

    access_log /var/log/nginx/access.log combined if=$loggable;
    access_log /var/log/nginx/junk.log combined if=$junk;

    # Отбрасывать типовые сканирования несуществующих путей
    if ($junk) {
        return 444;
    }

    location ^~ /static/ {
        alias /opt/alyanovel/server/static/;
        limit_conn connperip 50;
        expires 7d;
        add_header Cache-Control "public, immutable";   

    }

    location / {
        limit_req zone=perip burst=40 nodelay;
        limit_conn connperip 20;

        proxy_pass http://backend;
        proxy_http_version 1.1;
        proxy_set_header Connection "";

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        proxy_intercept_errors on;
    }

    # Админ-панели может потребоваться загрузка больших файлов
    location ^~ /admin {
        client_max_body_size 300m;
        limit_req zone=perip burst=40 nodelay;
        limit_conn connperip 20;

        proxy_pass http://backend;
        proxy_http_version 1.1;
        proxy_set_header Connection "";

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        proxy_intercept_errors on;
    }

    # Если FastAPI недоступен, отдавать 503 вместо 502 (более корректный HTTP код)
    error_page 502 =503 @upstream_error;
    
    location @upstream_error {
	    return 503;
    }


    listen 443 ssl; # managed by Certbot
    http2 on;
    ssl_certificate /etc/letsencrypt/live/alyanovel.ru/fullchain.pem; # managed by Certbot
    ssl_certificate_key /etc/letsencrypt/live/alyanovel.ru/privkey.pem; # managed by Certbot
    include /etc/letsencrypt/options-ssl-nginx.conf; # managed by Certbot
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem; # managed by Certbot
}

server {
    listen 80;
    server_name alyanovel.ru www.alyanovel.ru;
    return 301 https://$host$request_uri;
}
```

Пути в `alias`, `root` и сертификатах должны совпадать с реальным расположением файлов на сервере.

Включить сайт и проверить конфигурацию:

```bash
sudo ln -s /etc/nginx/sites-available/alyanovel /etc/nginx/sites-enabled/alyanovel
sudo nginx -t
sudo systemctl reload nginx
```

Если ссылка уже существует, повторно создавать её не нужно.
Проверьте, что DNS-записи обоих доменов указывают на IP сервера, а порты 80 и 443 доступны извне.

### 8) Установить и настроить Fail2ban (необязательно)

Fail2ban рекомендуется как дополнительный уровень защиты. Он анализирует логи и временно блокирует IP-адреса, с которых идут повторяющиеся подозрительные запросы или неудачные попытки входа по SSH. Он не заменяет обновления системы, firewall и надёжные пароли.

<a href="#9-проверка-и-обновление">Пропустить этот шаг</a>

```bash
sudo apt install -y fail2ban
sudo systemctl enable --now fail2ban
```

#### 8.1) Общие настройки Fail2ban

Создать файл:

```bash
sudo nano /etc/fail2ban/fail2ban.local
```

```ini
[Definition]
dbpurgeage = 8d
```

#### 8.2) Фильтр Nginx для подозрительных URL

Создать файл:

```bash
sudo nano /etc/fail2ban/filter.d/nginx-junk.conf
```

```ini
[Definition]
failregex = ^<HOST> -
```

Фильтр рассчитан на `combined`-формат access log и на отдельный `junk.log`, в который Nginx записывает только запросы, отмеченные переменной `$junk`.

#### 8.3) Настройки jail

Создать файл:

```bash
sudo nano /etc/fail2ban/jail.d/alyanovel.local
```

```ini
[DEFAULT]
ignoreip = 127.0.0.1/8 ::1
bantime = 1h
findtime = 10m
maxretry = 5
bantime.increment = true
bantime.maxtime = 4w

[sshd]
enabled = true
mode = aggressive
backend = systemd
maxretry = 4

[nginx-junk]
enabled = true
backend = auto
port = http,https
filter = nginx-junk
logpath = /var/log/nginx/junk.log
maxretry = 2
findtime = 10m
bantime = 1d

[nginx-limit-req]
enabled = true
backend = auto
port = http,https
filter = nginx-limit-req
logpath = /var/log/nginx/error.log
maxretry = 30
findtime = 1m
bantime = 1h

[recidive]
enabled = true
backend = auto
logpath = /var/log/fail2ban.log
banaction = %(banaction_allports)s
maxretry = 3
findtime = 1d
bantime = 1w
```

Важно: конфигурация jail хранится в `/etc/fail2ban/jail.d/*.local` или `/etc/fail2ban/jail.local`. Не сохраняйте jail-настройки в `/etc/fail2ban/junk.local` — Fail2ban не читает этот файл автоматически. Фильтры хранятся отдельно в `/etc/fail2ban/filter.d/`.

Перед запуском проверьте, что Nginx пишет логи по указанным путям, а встроенный фильтр `nginx-limit-req` присутствует в установленной версии Fail2ban.

```bash
sudo fail2ban-client -t
# проверить конфигурацию

sudo systemctl restart fail2ban
sudo systemctl status fail2ban

sudo fail2ban-client status
sudo fail2ban-client status nginx-junk
sudo fail2ban-client status nginx-limit-req
sudo fail2ban-client status sshd
```

Если вы подключаетесь к VPS по SSH, добавьте свой постоянный IP в `ignoreip`, чтобы случайно не заблокировать себя. Не добавляйте туда широкие диапазоны адресов без необходимости.

### 9) Проверка и обновление

```bash
sudo nginx -t
sudo systemctl status nginx
sudo systemctl status alyanovel
sudo systemctl status fail2ban
```

Nginx из официального репозитория обновляется через обычный пакетный менеджер:

```bash
sudo apt update
sudo apt install --only-upgrade nginx
```

После обновления проверяйте конфигурацию и перечитывайте службу:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

После этого сайт должен быть доступен:

- https://alyanovel.ru
- https://www.alyanovel.ru