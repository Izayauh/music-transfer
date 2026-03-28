"""Flask web app — the main entry point users interact with."""

import json
import threading
import webbrowser
from flask import Flask, render_template, request, redirect, jsonify, Response
from . import config
from . import spotify_client as sp
from . import youtube_client as yt
from . import transfer

app = Flask(__name__)

# Global transfer state for SSE progress
_transfer_state = {
    "running": False,
    "events": [],
}


# ── Pages ────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    cfg = config.load_config()
    return render_template("index.html",
        configured=config.is_configured(),
        spotify_connected=sp.is_connected(),
        youtube_connected=yt.is_connected(),
        config=cfg,
    )


# ── Setup ────────────────────────────────────────────────────────────────

@app.route("/save-config", methods=["POST"])
def save_config():
    data = request.json
    cfg = config.load_config()
    cfg["spotify_client_id"] = data.get("spotify_client_id", "").strip()
    cfg["spotify_client_secret"] = data.get("spotify_client_secret", "").strip()
    cfg["google_client_id"] = data.get("google_client_id", "").strip()
    cfg["google_client_secret"] = data.get("google_client_secret", "").strip()
    config.save_config(cfg)
    return jsonify({"ok": True})


# ── OAuth Flows ──────────────────────────────────────────────────────────

@app.route("/connect/spotify")
def connect_spotify():
    cfg = config.load_config()
    return redirect(sp.get_auth_url(cfg["spotify_client_id"]))


@app.route("/callback/spotify")
def callback_spotify():
    code = request.args.get("code")
    error = request.args.get("error")
    if error:
        return f"Spotify auth error: {error}. <a href='/'>Go back</a>"
    cfg = config.load_config()
    sp.exchange_code(code, cfg["spotify_client_id"], cfg["spotify_client_secret"])
    return redirect("/")


@app.route("/connect/youtube")
def connect_youtube():
    cfg = config.load_config()
    return redirect(yt.get_auth_url(cfg["google_client_id"]))


@app.route("/callback/youtube")
def callback_youtube():
    code = request.args.get("code")
    error = request.args.get("error")
    if error:
        return f"YouTube auth error: {error}. <a href='/'>Go back</a>"
    cfg = config.load_config()
    yt.exchange_code(code, cfg["google_client_id"], cfg["google_client_secret"])
    return redirect("/")


# ── Library Data ─────────────────────────────────────────────────────────

@app.route("/api/spotify/library")
def spotify_library():
    """Fetch the user's Spotify liked songs and playlists."""
    try:
        cfg = config.load_config()
        token = sp.get_access_token(cfg["spotify_client_id"], cfg["spotify_client_secret"])
        profile = sp.get_user_profile(token)
        playlists = sp.get_playlists(token)
        liked_count = _get_liked_count(token)
        return jsonify({
            "user": profile.get("display_name", ""),
            "liked_songs": liked_count,
            "playlists": playlists,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def _get_liked_count(token: str) -> int:
    import requests
    resp = requests.get(
        "https://api.spotify.com/v1/me/tracks?limit=1",
        headers={"Authorization": f"Bearer {token}"},
    )
    resp.raise_for_status()
    return resp.json().get("total", 0)


@app.route("/api/youtube/library")
def youtube_library():
    """Fetch the user's YouTube Music playlists."""
    try:
        cfg = config.load_config()
        token = yt.get_access_token(cfg["google_client_id"], cfg["google_client_secret"])
        channel = yt.get_channel_name(token)
        playlists = yt.get_playlists(token)
        return jsonify({
            "user": channel,
            "playlists": playlists,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Transfer ─────────────────────────────────────────────────────────────

@app.route("/api/transfer", methods=["POST"])
def start_transfer():
    """Start a transfer job. Runs in background, progress via SSE."""
    if _transfer_state["running"]:
        return jsonify({"error": "Transfer already running"}), 409

    data = request.json
    direction = data.get("direction")  # "spotify_to_youtube" or "youtube_to_spotify"
    items = data.get("items", [])      # [{"type": "liked" | "playlist", "id": ..., "name": ...}]

    if not items:
        return jsonify({"error": "No items selected"}), 400

    _transfer_state["running"] = True
    _transfer_state["events"] = []

    thread = threading.Thread(target=_run_transfer, args=(direction, items), daemon=True)
    thread.start()

    return jsonify({"ok": True})


def _run_transfer(direction: str, items: list[dict]):
    """Background transfer worker."""
    cfg = config.load_config()

    def emit(event_type, data):
        _transfer_state["events"].append({"type": event_type, "data": data})

    try:
        for item in items:
            name = item["name"]
            emit("playlist_start", {"name": name})

            if direction == "spotify_to_youtube":
                token = sp.get_access_token(cfg["spotify_client_id"], cfg["spotify_client_secret"])
                if item["type"] == "liked":
                    tracks = sp.get_liked_songs(token)
                else:
                    tracks = sp.get_playlist_tracks(token, item["id"])

                def cb(cur, tot, track, status):
                    emit("track", {"current": cur, "total": tot, "track": track, "status": status})

                result = transfer.transfer_spotify_to_youtube(name, tracks, progress_cb=cb)

            else:  # youtube_to_spotify
                yt_token = yt.get_access_token(cfg["google_client_id"], cfg["google_client_secret"])
                tracks = yt.get_playlist_tracks(yt_token, item["id"])

                def cb(cur, tot, track, status):
                    emit("track", {"current": cur, "total": tot, "track": track, "status": status})

                result = transfer.transfer_youtube_to_spotify(name, tracks, progress_cb=cb)

            emit("playlist_done", {
                "name": name,
                "added": result["added"],
                "not_found": result.get("not_found", []),
                "quota_hit": result.get("quota_hit", False),
            })

        emit("all_done", {})
    except Exception as e:
        emit("error", {"message": str(e)})
    finally:
        _transfer_state["running"] = False


@app.route("/api/transfer/progress")
def transfer_progress():
    """Server-Sent Events endpoint for live transfer progress."""
    def stream():
        sent = 0
        while True:
            events = _transfer_state["events"]
            while sent < len(events):
                evt = events[sent]
                yield f"data: {json.dumps(evt)}\n\n"
                sent += 1
                if evt["type"] in ("all_done", "error"):
                    return
            import time
            time.sleep(0.3)

    return Response(stream(), mimetype="text/event-stream")


@app.route("/api/transfer/status")
def transfer_status():
    return jsonify({"running": _transfer_state["running"]})


# ── Disconnect ───────────────────────────────────────────────────────────

@app.route("/disconnect/spotify", methods=["POST"])
def disconnect_spotify():
    tokens = config.load_tokens()
    tokens.pop("spotify", None)
    config.save_tokens(tokens)
    return jsonify({"ok": True})


@app.route("/disconnect/youtube", methods=["POST"])
def disconnect_youtube():
    tokens = config.load_tokens()
    tokens.pop("youtube", None)
    config.save_tokens(tokens)
    return jsonify({"ok": True})


def run():
    print("\n  music-transfer is running at http://localhost:5000\n")
    webbrowser.open("http://localhost:5000")
    app.run(port=5000, debug=False)
