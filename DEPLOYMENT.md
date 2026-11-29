# Deployment Guide — `utycc-hostel.run.place` (`myDigitalOcean`)

## Live Server Status
- **GitHub Public Repo:** https://github.com/UTYCC-IS-Department/utycc-hostels
- **Server:** `myDigitalOcean` (`ubuntu-s-1vcpu-512mb-10gb-sgp1`, Singapore)
- **Public IP:** `209.97.174.141`
- **OS:** Ubuntu 24.04.5 LTS (`512 MB` RAM + `1.0 GB` `/swapfile`)
- **Live HTTP URL:** http://209.97.174.141
- **Domain:** `utycc-hostel.run.place` *(Update DNS `A` record from `168.110.45.33` → `209.97.174.141`, then run Certbot below for HTTPS)*

---

## Why Nginx Instead of Apache?
- **Low RAM Footprint:** Nginx uses ~10–15 MB RAM (event-driven), ideal for a 512 MB VPS (total server usage with Ubuntu + Nginx + Python `server.py` is only **~169 MB**).
- **Reverse Proxy:** Cleanly forwards HTTP/HTTPS traffic on ports `80`/`443` to `127.0.0.1:8080`.
- **Easy SSL:** `certbot --nginx` automatically configures Let's Encrypt HTTPS certificates and auto-renewal.

---

## What Was Installed & Configured

### 1. 1 GB Swap File
```bash
fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

### 2. Application & `systemd` Service (`/etc/systemd/system/utycc-hostels.service`)
Cloned to `/opt/utycc-hostels` (owned by `www-data:www-data`):
```ini
[Unit]
Description=UTYCC Hostels Web Server (Python + SQLite)
After=network.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=/opt/utycc-hostels
ExecStart=/usr/bin/python3 /opt/utycc-hostels/server.py 8080
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

### 3. Nginx Config (`/etc/nginx/sites-available/utycc-hostel`)
```nginx
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name utycc-hostel.run.place 209.97.174.141 _;

    client_max_body_size 5M;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### 4. Certbot Installed (`python3-certbot-nginx`)
Once your DNS `A` record for `utycc-hostel.run.place` points to **`209.97.174.141`**, run on `myDigitalOcean`:
```bash
certbot --nginx -d utycc-hostel.run.place
```

### 5. Updating the App Later
```bash
ssh myDigitalOcean "git -C /opt/utycc-hostels pull && systemctl restart utycc-hostels"
```
