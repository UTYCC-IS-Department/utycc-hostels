# UTYCC Hostels (`UTYCC အဆောင်များ`)

Mobile-first, zero-dependency web directory for student hostels near **UTYCC (University of Technology, Yatanarpon Cyber City — Pyin Oo Lwin)**.

## Features
- **Myanmar Native UI (`မြန်မာ`)** with live **`EN` / `မြန်မာ`** toggle
- **2-Card Mobile Grid** prioritizing **Phone Number**, **Location**, and **Price**
- **Interactive Map View** (Google Maps & OpenStreetMap tiles — free, no API key) centered on UTYCC Campus
- **Senior Community Flow (`+ ထည့်/ပြင်`)**: Community Rules gate → Compact Manage List → Add/Edit Form (Phone Number at top, Google Maps Link extract/copy + Tap-on-Map Pin Picker)
- **Multi-Senior Safe Publishing**: SQLite (`hostels.db`) backend with per-hostel delta publishing and change history
- **Senior Guide PDF**: [UTYCC_Hostels_Senior_Guide_MM.pdf](UTYCC_Hostels_Senior_Guide_MM.pdf)

## Install as Phone App (PWA)
Open **https://utycc-hostel.run.place** on your phone:
- **Android (Chrome):** Tap **`📲 App ထည့်`** in the top bar (or Chrome **`⋮` → Add to Home screen / Install app**).
- **iPhone (Safari):** Tap **Share (`⬆️`) → Add to Home Screen → Add**.
- *(If opened inside Messenger/Telegram, tap **Open in Chrome / Safari** first.)*

## Quick Start

```bash
python3 server.py 8080
```

Open **http://localhost:8080** in your browser.
