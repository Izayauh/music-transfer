"""YouTube Music OAuth + API — search, create playlists, add tracks."""

import time
import sys
import urllib.parse
import requests as req
from .config import load_tokens, save_tokens

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_API_BASE = "https://www.googleapis.com/youtube/v3"
REDIRECT_URI = "http://localhost:5000/callback/youtube"
SCOPES = "https://www.googleapis.com/auth/youtube"


def get_auth_url(client_id: str) -> str:
    """Generate the Google OAuth URL."""
    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_code(code: str, client_id: str, client_secret: str) -> dict:
    """Exchange authorization code for tokens."""
    resp = req.post(GOOGLE_TOKEN_URL, data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": client_id,
        "client_secret": client_secret,
    })
    resp.raise_for_status()
    data = resp.json()

    tokens = load_tokens()
    tokens["youtube"] = {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token", ""),
        "expires_at": time.time() + data.get("expires_in", 3600),
    }
    save_tokens(tokens)
    return tokens["youtube"]


def refresh_access_token(client_id: str, client_secret: str) -> str:
    """Refresh the YouTube access token."""
    tokens = load_tokens()
    yt = tokens.get("youtube", {})
    if not yt.get("refresh_token"):
        raise ValueError("No YouTube refresh token — reconnect your account")

    resp = req.post(GOOGLE_TOKEN_URL, data={
        "grant_type": "refresh_token",
        "refresh_token": yt["refresh_token"],
        "client_id": client_id,
        "client_secret": client_secret,
    })
    resp.raise_for_status()
    data = resp.json()

    yt["access_token"] = data["access_token"]
    yt["expires_at"] = time.time() + data.get("expires_in", 3600)
    tokens["youtube"] = yt
    save_tokens(tokens)
    return yt["access_token"]


def get_access_token(client_id: str, client_secret: str) -> str:
    """Get a valid access token, refreshing if needed."""
    tokens = load_tokens()
    yt = tokens.get("youtube", {})
    if not yt.get("access_token"):
        raise ValueError("Not connected to YouTube")
    if time.time() > yt.get("expires_at", 0) - 60:
        return refresh_access_token(client_id, client_secret)
    return yt["access_token"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def is_connected() -> bool:
    tokens = load_tokens()
    return bool(tokens.get("youtube", {}).get("refresh_token"))


def get_channel_name(token: str) -> str:
    """Get the connected user's channel name."""
    resp = req.get(
        f"{YT_API_BASE}/channels",
        headers=_headers(token),
        params={"part": "snippet", "mine": "true"},
    )
    resp.raise_for_status()
    items = resp.json().get("items", [])
    return items[0]["snippet"]["title"] if items else "Unknown"


def search(token: str, query: str, retries: int = 3) -> str | None:
    """Search YouTube for a music video. Returns video ID or None."""
    for attempt in range(retries):
        resp = req.get(
            f"{YT_API_BASE}/search",
            headers=_headers(token),
            params={
                "q": query,
                "part": "snippet",
                "maxResults": 1,
                "type": "video",
                "videoCategoryId": "10",
            },
        )
        if resp.status_code == 403 and "quotaExceeded" in resp.text:
            return "__QUOTA_EXCEEDED__"
        if resp.status_code == 200:
            items = resp.json().get("items", [])
            return items[0]["id"]["videoId"] if items else None
        if attempt < retries - 1:
            time.sleep(2 ** attempt)
    return None


def create_playlist(token: str, title: str, description: str = "") -> str:
    """Create a YouTube playlist. Returns playlist ID."""
    resp = req.post(
        f"{YT_API_BASE}/playlists",
        headers={**_headers(token), "Content-Type": "application/json"},
        params={"part": "snippet,status"},
        json={
            "snippet": {"title": title, "description": description},
            "status": {"privacyStatus": "private"},
        },
    )
    resp.raise_for_status()
    return resp.json()["id"]


def add_to_playlist(token: str, playlist_id: str, video_id: str, retries: int = 3) -> bool:
    """Add a video to a playlist."""
    for attempt in range(retries):
        resp = req.post(
            f"{YT_API_BASE}/playlistItems",
            headers={**_headers(token), "Content-Type": "application/json"},
            params={"part": "snippet"},
            json={
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {"kind": "youtube#video", "videoId": video_id},
                }
            },
        )
        if resp.status_code == 200 or resp.status_code == 201:
            return True
        if resp.status_code == 409 or "duplicate" in resp.text.lower():
            return True
        if resp.status_code == 403 and "quotaExceeded" in resp.text:
            return False
        if attempt < retries - 1:
            time.sleep(2 ** attempt)
    return False


def get_playlists(token: str) -> list[dict]:
    """Get all of the user's YouTube playlists."""
    playlists = []
    params = {"part": "snippet,contentDetails", "mine": "true", "maxResults": 50}
    while True:
        resp = req.get(f"{YT_API_BASE}/playlists", headers=_headers(token), params=params)
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("items", []):
            playlists.append({
                "id": item["id"],
                "name": item["snippet"]["title"],
                "tracks": item["contentDetails"]["itemCount"],
            })
        next_page = data.get("nextPageToken")
        if not next_page:
            break
        params["pageToken"] = next_page
    return playlists


def get_playlist_tracks(token: str, playlist_id: str) -> list[dict]:
    """Get all tracks from a YouTube playlist."""
    tracks = []
    params = {"part": "snippet", "playlistId": playlist_id, "maxResults": 50}
    while True:
        resp = req.get(f"{YT_API_BASE}/playlistItems", headers=_headers(token), params=params)
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("items", []):
            snippet = item["snippet"]
            tracks.append({
                "title": snippet.get("title", ""),
                "artist": "",
                "video_id": snippet["resourceId"]["videoId"],
            })
        next_page = data.get("nextPageToken")
        if not next_page:
            break
        params["pageToken"] = next_page
    return tracks
