"""Record the MoveBrief demo against the live site, narrated from the live digest.

    python3 ops/demo.py prepare|audio|record|build|all
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
AUDIO = ROOT / "demo-audio"
SHOTS = ROOT / "docs" / "screenshots"
FFMPEG = "/workspace/.tools/ffstatic/ffmpeg-7.0.2-amd64-static/ffmpeg"
FFPROBE = "/workspace/.tools/ffstatic/ffmpeg-7.0.2-amd64-static/ffprobe"
BASE = "https://check.amerb.com/movebrief"
VOICE = "en-US-AvaNeural"
PLAN_FILE = ROOT / "demo-run.json"


def get(path: str) -> dict:
    request = urllib.request.Request(BASE + path, headers={"User-Agent": "MoveBrief-demo/1.0"})
    with urllib.request.urlopen(request, timeout=180) as response:
        body = response.read().decode()
    return json.loads(body)


def money(value: float) -> str:
    return f"{value:,.0f}"


def signed_money(value: float) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.0f}"


def trend_sentence(brief: dict) -> str:
    """One true sentence about the 24h move and the sampled flow: they can agree or disagree."""
    change = brief["market"].get("change_h24") or 0.0
    net = brief["flow"].get("net_usd") or 0.0
    symbol = brief["token"]["symbol"]
    label = brief["verdict"]["label"]
    side = "selling" if net < 0 else "buying"
    conflict = (change > 0 and net < 0) or (change < 0 and net > 0)
    if conflict and abs(change) >= 3:
        return (f"{symbol} is {change:+.1f} percent over 24 hours, while the sampled trades show net {side} of "
                f"{money(abs(net))} dollars. They are different windows and they point opposite ways, so the page "
                f"prints both instead of picking one.")
    return (f"{symbol} is {change:+.1f} percent over 24 hours, and the sampled window agrees: net {side} of "
            f"{money(abs(net))} dollars across {brief['flow']['traders']} wallets. The label, {label}, comes from "
            f"those rows, and the window is printed next to it.")


def prepare() -> None:
    data = get("/api/digest")
    movers = data["summary"]["movers"]
    pick = max(movers, key=lambda m: abs(m.get("net_usd") or 0))
    brief = get(f"/api/brief/{pick['mint']}")
    flow = brief["flow"]
    chain = (brief.get("chain") or [{}])[0]
    top_pool_share = max((p["share"] for p in brief["pools"]), default=0)
    segments = [
        ("A price line tells you a Solana token moved. It does not tell you who moved it. MoveBrief reads the trades "
         "around the move, and then checks the biggest one on the chain itself.", "home"),
        (f"Today's brief covers {data['summary']['count']} tokens from CoinGecko's trending pools. Across them, "
         f"{data['summary']['up']} {'is' if data['summary']['up'] == 1 else 'are'} being net bought and "
         f"{data['summary']['down']} {'is' if data['summary']['down'] == 1 else 'are'} net sold, "
         f"for a combined net flow of {signed_money(data['summary']['net_usd'])} in the trade window.", "summary"),
        (trend_sentence(brief), "card"),
        (f"Open it and the verdict comes with its receipts. {flow['count']} trades, {flow['traders']} wallets, "
         f"buy {money(flow['buy_usd'])} against sell {money(flow['sell_usd'])}: a net of {money(flow['net_usd'])}. "
         f"The largest single trade was {money(flow['largest']['volume_usd'] if flow['largest'] else 0)}, "
         f"and the busiest wallet carried {(flow['top_trader']['share'] * 100):.0f} percent of the volume.", "verdict"),
        (f"It also names the place: {top_pool_share * 100:.0f} percent of the volume went through one pool, out of "
         f"{brief['market']['pools']} pools and {money(brief['market']['reserve_usd'])} of liquidity. "
         f"A move in one book is not the token's whole market.", "pools"),
        (f"Then the check a chart cannot do. The largest trade is fetched from the Solana RPC by signature, and "
         f"the transaction's own token balances are compared with the size CoinGecko reported: "
         f"{'a ' + format(chain.get('difference_pct', 0), '.2f') + ' percent difference at slot ' + str(chain.get('slot')) if chain.get('verified') else 'the page prints what the chain said'}"
         + (", signed by the wallet the index attributes the trade to." if chain.get("signer_matches") else "."), "chain"),
        ("The wallet list is public addresses, the news card only shows headlines CoinGecko ties to the coin, and the "
         "verdict thresholds are printed, so you can disagree with the label using the same numbers.", "wallets"),
        ("And it publishes: the same briefs as plain text, one digest per day, ready for a channel or a post.",
         "digest"),
        ("MoveBrief. What moved on Solana, and who moved it.", "close"),
    ]
    PLAN_FILE.write_text(json.dumps({"mint": pick["mint"], "segments": segments}, indent=1))
    print("token", brief["token"]["symbol"], pick["mint"])
    for text, _ in segments:
        print("-", text[:100], "...")


def segments():
    if not PLAN_FILE.exists():
        prepare()
    return [tuple(item) for item in json.loads(PLAN_FILE.read_text())["segments"]]


def mint() -> str:
    return json.loads(PLAN_FILE.read_text())["mint"]


def tts(segs) -> list[float]:
    AUDIO.mkdir(parents=True, exist_ok=True)
    for old in AUDIO.glob("*.mp3"):
        old.unlink()
    durations = []
    for index, (text, _) in enumerate(segs):
        path = AUDIO / f"{index:02d}.mp3"
        import edge_tts
        asyncio.run(edge_tts.Communicate(text, VOICE, rate="-5%").save(str(path)))
        out = subprocess.run([FFPROBE, "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
                             capture_output=True, text=True, check=True)
        durations.append(float(json.loads(out.stdout)["format"]["duration"]) + 0.4)
    return durations


def stamp(seconds: float, sep: str) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours):02d}:{int(minutes):02d}:{secs:06.3f}".replace(".", sep)


def wrap(text: str, width: int) -> str:
    words, lines, line = text.split(), [], ""
    for word in words:
        if len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        lines.append(line)
    return "\n".join(lines)


def build_video(video: Path, durations: list[float], segs) -> None:
    listing = AUDIO / "list.txt"
    listing.write_text("\n".join(f"file '{AUDIO / f'{i:02d}.mp3'}'" for i in range(len(durations))))
    narration = AUDIO / "narration.mp3"
    subprocess.run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c:a", "libmp3lame", "-q:a", "3", str(narration)], check=True, capture_output=True)
    ass = ROOT / "demo-movebrief.ass"
    header = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1600\nPlayResY: 950\n"
              "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
              "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
              "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
              "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
              "Style: Caption,DejaVu Sans,22,&H00FFFFFF,&H00FFFFFF,&H66000000,&H66000000,"
              "0,0,0,0,100,100,0,0,3,12,0,2,120,120,26,1\n\n[Events]\n"
              "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    events, t = [], 0.0
    for index, (text, _) in enumerate(segs):
        end = t + durations[index]
        body = "\\N".join(wrap(text, 92).split("\n"))
        events.append(f"Dialogue: 0,{stamp(t, '.')[:-1]},{stamp(end - 0.15, '.')[:-1]},Caption,,0,0,0,,{body}")
        t = end
    ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    final = ROOT / "demo.mp4"
    subprocess.run([FFMPEG, "-y", "-i", str(video), "-i", str(narration), "-vf", f"ass={ass}",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(final)],
                   check=True, capture_output=True)
    print("final video:", final, final.stat().st_size)


def main() -> None:
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    if stage == "prepare":
        prepare()
        return
    if stage == "all":
        prepare()
    segs = segments()
    durations = tts(segs)
    print("narration seconds:", round(sum(durations), 1), flush=True)
    if stage == "audio":
        return
    out_dir = ROOT / "demo-raw"
    raw_json = out_dir / "raw.json"
    if stage == "build":
        build_video(Path(json.loads(raw_json.read_text())["video"]), durations, segs)
        return

    with sync_playwright() as p:
        browser = p.chromium.launch(env={**os.environ,
                                        "LD_LIBRARY_PATH": "/workspace/.libs/usr/lib/x86_64-linux-gnu"})
        context = browser.new_context(viewport={"width": 1600, "height": 950},
                                      record_video_dir=str(out_dir),
                                      record_video_size={"width": 1600, "height": 950})
        page = context.new_page()
        started = time.monotonic()

        def cue(index: int) -> None:
            remaining = started + sum(durations[:index]) - time.monotonic()
            if remaining > 0:
                page.wait_for_timeout(int(remaining * 1000))

        page.goto(BASE, wait_until="networkidle", timeout=180000)
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "home.png"))
        page.screenshot(path=str(SHOTS / "home-full.png"), full_page=True)
        cue(1)
        page.locator("section.stats").scroll_into_view_if_needed()
        page.wait_for_timeout(700)
        cue(2)
        page.locator("article.mover").first.scroll_into_view_if_needed()
        page.wait_for_timeout(800)
        cue(3)
        page.goto(f"{BASE}/brief/{mint()}", wait_until="networkidle", timeout=180000)
        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / "brief-top.png"))
        page.screenshot(path=str(SHOTS / "brief-full.png"), full_page=True)
        cue(4)
        page.locator("table.venues").first.scroll_into_view_if_needed()
        page.wait_for_timeout(900)
        cue(5)
        page.locator(".chainrow").first.scroll_into_view_if_needed()
        page.wait_for_timeout(1000)
        cue(6)
        page.locator("section.grid.two").last.scroll_into_view_if_needed()
        page.wait_for_timeout(900)
        cue(7)
        page.goto(f"{BASE}/digest.txt", wait_until="networkidle", timeout=180000)
        page.wait_for_timeout(900)
        page.screenshot(path=str(SHOTS / "digest-text.png"))
        remaining = started + sum(durations) - time.monotonic()
        if remaining > 0:
            page.wait_for_timeout(int(remaining * 1000))
        video = page.video.path() if page.video else None
        context.close()
        browser.close()

    print("raw video:", video, flush=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_json.write_text(json.dumps({"video": str(video)}))
    build_video(Path(video), durations, segs)


if __name__ == "__main__":
    main()
