"""Spotify OAuth + API — read library, search, create playlists."""

import time
import urllib.parse
import requests
from .config import load_tokens, save_tokens

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_BASE = "https://api.spotify.com/v1"
REDIRECT_URI = "http://localhost:5000/callback/spotify"
SCOPES = "user-library-read playlist-read-private playlist-modify-private playlist-modify-public"


def get_auth_url(client_id: str) -> str:
    """Generate the Spotify OAuth URL for the user to visit."""
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "show_dialog": "true",
    }
    return f"{SPOTIFY_AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_code(code: str, client_id: str, client_secret: str) -> dict:
    """Exchange authorization code for access + refresh tokens."""
    resp = requests.post(SPOTIFY_TOKEN_URL, data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": client_id,
        "client_secret": client_secret,
    })
    resp.raise_for_status()
    data = resp.json()

    tokens = load_tokens()
    tokens["spotify"] = {
        "access_token": data["access_token"],
        "refresh_token": data["refresh_token"],
        "expires_at": time.time() + data["expires_in"],
    }
    save_tokens(tokens)
    return tokens["spotify"]


def refresh_access_token(client_id: str, client_secret: str) -> str:
    """Refresh the Spotify access token."""
    tokens = load_tokens()
    sp = tokens.get("spotify", {})
    if not sp.get("refresh_token"):
        raise ValueError("No Spotify refresh token — reconnect your account")

    resp = requests.post(SPOTIFY_TOKEN_URL, data={
        "grant_type": "refresh_token",
        "refresh_token": sp["refresh_token"],
        "client_id": client_id,
        "client_secret": client_secret,
    })
    resp.raise_for_status()
    data = resp.json()

    sp["access_token"] = data["access_token"]
    sp["expires_at"] = time.time() + data["expires_in"]
    if "refresh_token" in data:
        sp["refresh_token"] = data["refresh_token"]
    tokens["spotify"] = sp
    save_tokens(tokens)
    return sp["access_token"]


def get_access_token(client_id: str, client_secret: str) -> str:
    """Get a valid access token, refreshing if needed."""
    tokens = load_tokens()
    sp = tokens.get("spotify", {})
    if not sp.get("access_token"):
        raise ValueError("Not connected to Spotify")
    if time.time() > sp.get("expires_at", 0) - 60:
        return refresh_access_token(client_id, client_secret)
    return sp["access_token"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def is_connected() -> bool:
    tokens = load_tokens()
    return bool(tokens.get("spotify", {}).get("refresh_token"))


def get_user_profile(token: str) -> dict:
    resp = requests.get(f"{SPOTIFY_API_BASE}/me", headers=_headers(token))
    resp.raise_for_status()
    return resp.json()


def get_liked_songs(token: str) -> list[dict]:
    """Fetch all liked/saved songs."""
    songs = []
    url = f"{SPOTIFY_API_BASE}/me/tracks?limit=50"
    while url:
        resp = requests.get(url, headers=_headers(token))
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("items", []):
            t = item.get("track", {})
            artists = ", ".join(a["name"] for a in t.get("artists", []))
            songs.append({
                "title": t.get("name", ""),
                "artist": artists,
                "album": t.get("album", {}).get("name", ""),
            })
        url = data.get("next")
    return songs


def get_playlists(token: str) -> list[dict]:
    """Fetch all user playlists (name, id, track count)."""
    playlists = []
    url = f"{SPOTIFY_API_BASE}/me/playlists?limit=50"
    while url:
        resp = requests.get(url, headers=_headers(token))
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("items", []):
            playlists.append({
                "id": item["id"],
                "name": item["name"],
                "tracks": item["tracks"]["total"],
            })
        url = data.get("next")
    return playlists


def get_playlist_tracks(token: str, playlist_id: str) -> list[dict]:
    """Fetch all tracks from a playlist."""
    tracks = []
    url = f"{SPOTIFY_API_BASE}/playlists/{playlist_id}/tracks?limit=100"
    while url:
        resp = requests.get(url, headers=_headers(token))
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("items", []):
            t = item.get("track")
            if not t:
                continue
            artists = ", ".join(a["name"] for a in t.get("artists", []))
            tracks.append({
                "title": t.get("name", ""),
                "artist": artists,
                "album": t.get("album", {}).get("name", ""),
            })
        url = data.get("next")
    return tracks


def search_track(token: str, query: str) -> str | None:
    """Search for a track. Returns track URI or None."""
    resp = requests.get(
        f"{SPOTIFY_API_BASE}/search",
        headers=_headers(token),
        params={"q": query, "type": "track", "limit": 1},
    )
    if resp.status_code == 429:
        wait = int(resp.headers.get("Retry-After", 5))
        time.sleep(wait)
        return search_track(token, query)
    resp.raise_for_status()
    items = resp.json().get("tracks", {}).get("items", [])
    return items[0]["uri"] if items else None


def create_playlist(token: str, name: str, description: str = "") -> str:
    """Create a playlist. Returns playlist ID."""
    user = get_user_profile(token)
    resp = requests.post(
        f"{SPOTIFY_API_BASE}/users/{user['id']}/playlists",
        headers=_headers(token),
        json={"name": name, "description": description, "public": False},
    )
    resp.raise_for_status()
    return resp.json()["id"]


def add_tracks_to_playlist(token: str, playlist_id: str, uris: list[str]):
    """Add tracks to a playlist (max 100 at a time)."""
    for i in range(0, len(uris), 100):
        batch = uris[i:i + 100]
        resp = requests.post(
            f"{SPOTIFY_API_BASE}/playlists/{playlist_id}/tracks",
            headers=_headers(token),
            json={"uris": batch},
        )
        resp.raise_for_status()
