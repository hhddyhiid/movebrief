"""MoveBrief web app: today's brief, one token's brief, and the digest as text."""
from __future__ import annotations

import os
import threading
import time

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for

from movebrief import BUILD_ID, __version__, fmt
from movebrief.config import HOST, PORT
from movebrief.engine import BriefError, Sources, build_brief, digest
from movebrief.http import UpstreamError

app = Flask(__name__, static_folder="static", template_folder="templates")
app.json.sort_keys = False
fmt.register(app)
_sources: Sources | None = None
_warmer_started = False


def start_warmer() -> None:
    """Keep the digest warm so a visitor never pays the cold cost."""
    global _warmer_started
    if _warmer_started:
        return
    _warmer_started = True

    def loop() -> None:
        while True:
            try:
                digest(sources(), force=True)
            except Exception:  # a warm-up never takes the site down
                pass
            time.sleep(240)

    threading.Thread(target=loop, daemon=True).start()


start_warmer()


def sources() -> Sources:
    global _sources
    if _sources is None:
        _sources = Sources.live()
    return _sources


@app.get("/")
def index():
    try:
        data = digest(sources())
    except UpstreamError as exc:
        return render_template("error.html", message=f"CoinGecko did not answer: {exc}", version=__version__), 502
    return render_template("index.html", d=data, version=__version__, build=BUILD_ID)


@app.get("/brief/<mint>")
def brief_page(mint: str):
    try:
        brief = build_brief(mint, sources())
    except BriefError as exc:
        return render_template("error.html", message=str(exc), version=__version__), 422
    except UpstreamError as exc:
        return render_template("error.html", message=f"Upstream failure: {exc}", version=__version__), 502
    return render_template("brief.html", b=brief, version=__version__, build=BUILD_ID)


@app.get("/lookup")
def lookup():
    """Accept a pasted mint (or a Solscan / GeckoTerminal URL) and open its brief."""
    raw = (request.args.get("mint") or "").strip()
    mint = raw.split("?")[0].rstrip("/").split("/")[-1] if "/" in raw else raw
    if not mint or not (32 <= len(mint) <= 44) or not all(c.isalnum() for c in mint):
        return render_template(
            "error.html",
            message=f"That does not look like a Solana mint address (got {len(mint)} characters). "
                    "Paste the 32-44 character address of the token itself, not its ticker.",
            version=__version__), 422
    return redirect(url_for("brief_page", mint=mint))


@app.get("/digest.txt")
def digest_text():
    try:
        data = digest(sources())
    except UpstreamError as exc:
        return Response(f"digest unavailable: {exc}\n", status=502, mimetype="text/plain")
    return Response(data["text"] + "\n", mimetype="text/plain; charset=utf-8")


@app.get("/api/digest")
def api_digest():
    try:
        data = digest(sources(), force=(request.args.get("force") == "1"))
    except UpstreamError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({k: v for k, v in data.items() if not k.startswith("_")})


@app.get("/api/brief/<mint>")
def api_brief(mint: str):
    try:
        brief = build_brief(mint, sources())
    except BriefError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 422
    except UpstreamError as exc:
        return jsonify({"ok": False, "error": f"upstream failure: {exc}"}), 502
    return jsonify(brief)


@app.get("/method")
def method():
    return render_template("method.html", version=__version__, build=BUILD_ID)


@app.get("/healthz")
def healthz():
    return jsonify({"ok": True, "version": __version__, "build": BUILD_ID})


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=os.getenv("DEBUG") == "1")
