"""Core transfer engine with progress callbacks."""

import time
import json
from pathlib import Path
from . import spotify_client as sp
from . import youtube_client as yt
from .config import load_config

PROGRESS_FILE = Path(__file__).parent.parent / "transfer_progress.json"


def _load_progress() -> dict:
    if PROGRESS_FILE.exists():
        with open(PROGRESS_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"playlists": {}}


def _save_progress(data: dict):
    with open(PROGRESS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def transfer_spotify_to_youtube(playlist_name: str, tracks: list[dict], progress_cb=None):
    """Transfer a list of tracks from Spotify to a YouTube Music playlist.

    Args:
        playlist_name: Name for the YouTube playlist.
        tracks: List of {"title": ..., "artist": ...} dicts.
        progress_cb: Optional callback(current, total, track_name, status).

    Returns:
        {"added": int, "not_found": list[str], "quota_hit": bool}
    """
    cfg = load_config()
    token = yt.get_access_token(cfg["google_client_id"], cfg["google_client_secret"])

    progress = _load_progress()
    pl_key = f"s2y_{playlist_name}"
    pl_data = progress["playlists"].get(pl_key, {})

    # Get or create playlist
    playlist_id = pl_data.get("remote_id")
    start_from = pl_data.get("done", 0)

    if not playlist_id:
        playlist_id = yt.create_playlist(token, playlist_name, "Imported from Spotify")
        progress["playlists"][pl_key] = {"remote_id": playlist_id, "done": 0}
        _save_progress(progress)

    total = len(tracks)
    added = 0
    not_found = []
    quota_hit = False

    for i in range(start_from, total):
        track = tracks[i]
        query = f"{track['artist']} - {track['title']}" if track.get("artist") else track["title"]

        if progress_cb:
            progress_cb(i + 1, total, query, "searching")

        # Refresh token if needed
        try:
            token = yt.get_access_token(cfg["google_client_id"], cfg["google_client_secret"])
        except Exception:
            pass

        video_id = yt.search(token, query)

        if video_id == "__QUOTA_EXCEEDED__":
            quota_hit = True
            progress["playlists"][pl_key]["done"] = i
            _save_progress(progress)
            if progress_cb:
                progress_cb(i + 1, total, query, "quota_exceeded")
            break

        if video_id:
            success = yt.add_to_playlist(token, playlist_id, video_id)
            if success:
                added += 1
                if progress_cb:
                    progress_cb(i + 1, total, query, "added")
            else:
                not_found.append(query)
                if progress_cb:
                    progress_cb(i + 1, total, query, "failed")
        else:
            not_found.append(query)
            if progress_cb:
                progress_cb(i + 1, total, query, "not_found")

        # Save progress every 5 tracks
        if (i + 1) % 5 == 0:
            progress["playlists"][pl_key]["done"] = i + 1
            _save_progress(progress)

        time.sleep(0.3)

    if not quota_hit:
        progress["playlists"][pl_key]["done"] = total
        _save_progress(progress)

    return {"added": added, "not_found": not_found, "quota_hit": quota_hit}


def transfer_youtube_to_spotify(playlist_name: str, tracks: list[dict], progress_cb=None):
    """Transfer tracks from YouTube to a Spotify playlist.

    Args:
        playlist_name: Name for the Spotify playlist.
        tracks: List of {"title": ..., "artist": ...} dicts.
        progress_cb: Optional callback(current, total, track_name, status).

    Returns:
        {"added": int, "not_found": list[str]}
    """
    cfg = load_config()
    token = sp.get_access_token(cfg["spotify_client_id"], cfg["spotify_client_secret"])

    progress = _load_progress()
    pl_key = f"y2s_{playlist_name}"
    pl_data = progress["playlists"].get(pl_key, {})

    playlist_id = pl_data.get("remote_id")
    start_from = pl_data.get("done", 0)

    if not playlist_id:
        playlist_id = sp.create_playlist(token, playlist_name, "Imported from YouTube Music")
        progress["playlists"][pl_key] = {"remote_id": playlist_id, "done": 0}
        _save_progress(progress)

    total = len(tracks)
    added = 0
    not_found = []

    for i in range(start_from, total):
        track = tracks[i]
        query = f"{track['artist']} {track['title']}" if track.get("artist") else track["title"]

        if progress_cb:
            progress_cb(i + 1, total, query, "searching")

        try:
            token = sp.get_access_token(cfg["spotify_client_id"], cfg["spotify_client_secret"])
        except Exception:
            pass

        uri = sp.search_track(token, query)
        if uri:
            sp.add_tracks_to_playlist(token, playlist_id, [uri])
            added += 1
            if progress_cb:
                progress_cb(i + 1, total, query, "added")
        else:
            not_found.append(query)
            if progress_cb:
                progress_cb(i + 1, total, query, "not_found")

        if (i + 1) % 5 == 0:
            progress["playlists"][pl_key]["done"] = i + 1
            _save_progress(progress)

        time.sleep(0.2)

    progress["playlists"][pl_key]["done"] = total
    _save_progress(progress)

    return {"added": added, "not_found": not_found}
