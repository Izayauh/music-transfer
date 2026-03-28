# music-transfer

Transfer your music library between **Spotify** and **YouTube Music** in either direction.

No CLI commands to memorize. No data exports to wait for. Just sign in to both accounts and pick what to move.

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

## How It Works

1. Run the app
2. Sign in to Spotify and YouTube Music (click two buttons)
3. Select playlists to transfer
4. Watch it go

The app runs locally on your machine. Your credentials never leave your computer.

## Setup

### Install

```bash
git clone https://github.com/YOUR_USERNAME/music-transfer.git
cd music-transfer
pip install -r requirements.txt
```

### Get API Credentials (one time, ~3 minutes)

**Spotify:**
1. Go to [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
2. Create an app
3. Set the redirect URI to `http://localhost:5000/callback/spotify`
4. Copy the **Client ID** and **Client Secret**

**YouTube Music:**
1. Go to [Google Cloud Console > Credentials](https://console.cloud.google.com/apis/credentials)
2. Create a project (if you don't have one)
3. Enable [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com)
4. Create an **OAuth client ID** (type: **Web application**)
5. Add `http://localhost:5000/callback/youtube` as an authorized redirect URI
6. Copy the **Client ID** and **Client Secret**

### Run

```bash
python -m music_transfer
```

Opens in your browser at `http://localhost:5000`. Paste your credentials on first launch, then just sign in and transfer.

## Features

- **Both directions** — Spotify to YouTube Music or YouTube Music to Spotify
- **Reads your library live** — no Spotify data export needed, pulls directly from the API
- **Auto-resume** — if YouTube's daily API quota runs out, just run it again tomorrow and it picks up where it left off
- **Progress tracking** — live progress bar with per-track status
- **Private playlists** — all created playlists are set to private by default

## YouTube API Quota

YouTube Data API v3 has a daily limit of 10,000 units. Each song costs ~150 units (search + add), so you can transfer roughly **65 songs per day**. For large libraries, the app saves progress and resumes automatically.

You can [request a quota increase](https://console.cloud.google.com/apis/api/youtube.googleapis.com/quotas) from Google if needed.

## Project Structure

```
music_transfer/
  app.py             — Web server and routes
  spotify_client.py  — Spotify OAuth and API
  youtube_client.py  — YouTube OAuth and API
  transfer.py        — Transfer engine with progress
  config.py          — Credential and token storage
  templates/         — HTML UI
  static/            — CSS
```

## License

MIT
