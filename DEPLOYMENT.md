# Deployment Guide — `utycc-hostel.run.place` (`myOracle2`)

## Current Check Status (Observed)
- **GitHub Public Repo:** https://github.com/UTYCC-IS-Department/utycc-hostels
- **DNS (`utycc-hostel.run.place`):** Resolves to `168.110.45.33` (`dig +short utycc-hostel.run.place`).
- **OS Detected on `myOracle2` (`oracle-sec`, user `opc`):** **Oracle Linux Server 9.8** (neither `nginx` nor `httpd`/`apache2` installed yet).
- **Why `dnf install` froze `myOracle2`:** During `sudo dnf install -y git nginx`, the connection closed (`Connection to 168.110.45.33 closed by remote host`) and subsequent SSH attempts timed out during banner exchange (`Connection timed out during banner exchange`). On Oracle Cloud Free Tier `1 GB RAM` VMs, `dnf` metadata caching can OOM-freeze the instance if swap is not enabled first.
- **How to recover `myOracle2`:** Open **Oracle Cloud Console → Compute → Instances → `myOracle2` (`oracle-sec`) → Reboot**. Then create a 1 GB swap file first before installing packages!

---

## Why Nginx Instead of Apache?

| Factor | **Nginx (Recommended)** | **Apache (`httpd`)** |
| :--- | :--- | :--- |
| **Memory Usage** | Very low (~10–25 MB RAM), event-driven — ideal for 1 GB RAM Oracle Free Tier VMs | Higher per-process/thread memory footprint |
| **Reverse Proxy to `server.py`** | Built-in `proxy_pass` with clean header forwarding and buffering | Requires `mod_proxy` + `mod_proxy_http` |
| **SSL (`certbot`)** | `certbot --nginx` auto-configures HTTPS & HTTP→HTTPS redirect cleanly | Works via `python3-certbot-apache`, slightly heavier config |

Because our backend is a lightweight Python `ThreadingHTTPServer` (`server.py` on port `8080`) with SQLite (`hostels.db`), **Nginx** acting as a reverse proxy on ports `80`/`443` is the fastest, lowest-RAM choice.

---

## Step-by-Step Server Setup (Once `myOracle2` SSH Responds)

### 0. Create 1 GB Swap First (Prevents `dnf` OOM Freeze on 1 GB RAM)
```bash
sudo fallocate -l 1G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### 1. Install Packages (Oracle Linux 9.8 `opc`)
```bash
sudo dnf install -y git nginx oracle-epel-release-el9
sudo dnf install -y certbot python3-certbot-nginx
```

### 2. Clone the Public Repository
```bash
sudo mkdir -p /opt/utycc-hostels
sudo chown -R opc:opc /opt/utycc-hostels
git clone https://github.com/UTYCC-IS-Department/utycc-hostels.git /opt/utycc-hostels
```

### 3. Create `systemd` Service (`/etc/systemd/system/utycc-hostels.service`)
Keeps `server.py` running in the background on `127.0.0.1:8080` and auto-restarts on reboot:

```ini
[Unit]
Description=UTYCC Hostels Web Server (Python + SQLite)
After=network.target

[Service]
Type=simple
User=opc
WorkingDirectory=/opt/utycc-hostels
ExecStart=/usr/bin/python3 /opt/utycc-hostels/server.py 8080
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Enable and start it:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now utycc-hostels
sudo systemctl status utycc-hostels
```

### 4. Configure Nginx Reverse Proxy (`/etc/nginx/conf.d/utycc-hostel.conf`)
```nginx
server {
    listen 80;
    server_name utycc-hostel.run.place;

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

Test and start Nginx:
```bash
sudo nginx -t
sudo systemctl enable --now nginx
```

### 5. Open Firewall & SELinux (Oracle Linux)
```bash
sudo firewall-cmd --permanent --add-service=http
sudo firewall-cmd --permanent --add-service=https
sudo firewall-cmd --reload

# Allow Nginx to connect to localhost:8080 under SELinux
sudo setsebool -P httpd_can_network_connect 1
```
*(Also ensure **ports 80 and 443** are allowed in **Oracle Cloud VCN → Security Lists → Ingress Rules** for `0.0.0.0/0`.)*

### 6. Enable Free HTTPS with Certbot
```bash
sudo certbot --nginx -d utycc-hostel.run.place
```

### 7. Verify Deployment
```bash
curl -I http://127.0.0.1:8080/api/hostels
curl -I https://utycc-hostel.run.place
```
