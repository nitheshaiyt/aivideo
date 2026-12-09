#!/usr/bin/env python3
"""Serve web/ with a fake /api (sample data) for local UI work and screenshots - no GitHub, no secrets.
  python scripts/dashboard_preview.py [port]     then open http://localhost:8765"""
import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
V = [("Can You Guess These 3 Octopus Superpowers?", "Interesting Facts Mix", "quiz", 48210, 3120),
     ("Your Brain Uses More Than 10% - But This Myth Has a Twist", "Interesting Facts Mix", "myth_fact", 22950, 1404),
     ("Top 5 Strangest Dinosaurs Ever Found", "Dinosaurs", "top_list", 18044, 990),
     ("What If the Moon Disappeared Tonight?", "Space", "what_if", 12380, 801),
     ("Tardigrades Survived Open Space", "Interesting Facts Mix", "standard", 9875, 640)]
DATA = {
    "login": {"authed": True},
    "stats": {"stats": {"at": "2026-11-29T22:00", "count": 41, "totals": {"views": 186430, "likes": 11872, "comments": 1290},
                        "by_niche": {"Interesting Facts Mix": {"videos": 29, "views": 121300, "likes": 7710},
                                     "Dinosaurs": {"videos": 7, "views": 41020, "likes": 2650},
                                     "Space": {"videos": 5, "views": 24110, "likes": 1512}},
                        "top": [{"id": f"vid{i}", "title": t, "niche": n, "format": f, "views": v, "likes": l}
                                for i, (t, n, f, v, l) in enumerate(V)]},
              "health": {"at": "2026-11-29T06:00", "checks": [
                  {"name": "YouTube OAuth", "ok": True, "info": "channel NidhiVerse Simplified, 1840 subs"},
                  {"name": "Facebook Page token", "ok": True, "info": "NidhiVerse Simplified never expires"},
                  {"name": "Pollinations text", "ok": True, "info": "200"}, {"name": "Edge TTS", "ok": True, "info": "1.1s"},
                  {"name": "Wikipedia", "ok": True, "info": "200"}, {"name": "Google Trends RSS", "ok": True, "info": "200"},
                  {"name": "YouTube quota today", "ok": True, "info": "6650 / 10000 units used"}]},
              "best": {"short": {"10": 0.84, "11": 1.12, "13": 0.95, "14": 1.31, "16": 1.02, "17": 1.18, "19": 1.46, "20": 1.22}},
              "quota": {"day": "2026-11-29", "used": 6650, "limit": 10000}},
    "approvals": {"approvals": [{"id": "20261129-143000-short", "title": "5 Animals That Can Survive Without Water", "mode": "short",
                                 "duration": 58, "niche": "Animals", "created": "2026-11-29T14:30",
                                 "assets": [{"id": 1, "name": "video.mp4", "size": 16800000}, {"id": 2, "name": "thumbnail.png", "size": 290000}]}],
                  "clips": [{"id": "c1", "title": "The 10% Brain Myth in 40 Seconds", "mode": "clip", "duration": 41,
                             "niche": "Interesting Facts Mix", "created": "2026-11-29T17:40",
                             "assets": [{"id": 3, "name": "clip1.mp4", "size": 12100000}]}], "followups": []},
    "niche": {"niche": {"niche": "Interesting Facts Mix", "description": "A rotating mix of mind-blowing facts.",
                        "categories": ["space and astronomy facts", "amazing animal facts", "human body facts"]}},
    "config?file=niches": {"data": {"short": [{"niche": "Dinosaurs", "duration": "7 days", "count": 10, "categories": ["fossils", "T. rex"]},
                                              {"niche": "Space", "duration": "14w", "count": 0, "categories": []}],
                                    "long": [{"niche": "Ancient Egypt", "duration": "3d", "count": 2, "categories": ["pyramids"]}]}},
    "config?file=calendar": {"data": {"entries": [
        {"id": "c1", "mode": "short", "date": "2026-12-01", "slot": "2", "topic": "Why flamingos are pink", "format": "quiz"},
        {"id": "c2", "mode": "long", "date": "2026-12-02", "slot": "long", "topic": "The Lost City of Atlantis", "series": "Lost Cities", "part": 1},
        {"id": "c3", "mode": "short", "when": "next", "topic": "Octopus dreams", "done": True, "result": {"title": "Do Octopuses Dream?"}}]}},
    "runs": {"runs": [{"name": "Scheduled Shorts", "event": "schedule", "status": "completed", "conclusion": "success",
                       "created_at": "2026-11-29T10:30:00Z", "url": "#", "run_number": 212},
                      {"name": "Manual video (dashboard)", "event": "workflow_dispatch", "status": "in_progress", "conclusion": None,
                       "created_at": "2026-11-29T09:01:00Z", "url": "#", "run_number": 17},
                      {"name": "Maintenance (hourly)", "event": "schedule", "status": "completed", "conclusion": "success",
                       "created_at": "2026-11-29T08:45:00Z", "url": "#", "run_number": 903}]},
}


# fix-9: sample presets (Presets list, activation, manual-form dropdowns). PRESET_THUMB=<png> serves a real thumbnail.
_SH = {"characters": [{"id": "ch-luna", "name": "Luna", "text": '{"name": "Luna", "voice": "Soft, gentle, soothing female voice"}',
                       "images": ["data/control/sheets/ch-luna-1.png"], "saved_at": "2026-12-09T12:00:00Z"},
                      {"id": "ch-professor-owl", "name": "Professor Owl", "text": '{"species": "owl", "outfit": "tweed jacket, round glasses"}',
                       "images": [], "saved_at": "2026-12-08T09:00:00Z"}],
       "styles": [{"id": "st-dreamy-mood", "name": "Dreamy cozy mood", "text": '{"palette": ["#7a4b2a", "#f2d7a6", "#e8a7c0"]}',
                   "images": ["data/control/sheets/st-dreamy-mood-1.png"], "saved_at": "2026-12-09T12:05:00Z"}],
       "active": {"character": "ch-luna", "style": "st-dreamy-mood", "modes": ["short", "long"], "from": "2026-12-09", "until": "2026-12-16", "days": 7}}
DATA["control"] = {"control": {"automation": {"enabled": True}, "schedule": {"presets": [], "active": None}, "sheets": _SH},
                   "in_force": {"automation": True, "schedule": {"shorts_per_day": 4, "long_per_week": 3, "source": "default"},
                                "sheets": _SH["active"]}, "today": "2026-12-09"}


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WEB), **k)

    def _api(self):
        key = self.path[len("/api/"):]
        if key.startswith("sheet_image"):
            import os
            f = os.environ.get("PRESET_THUMB")
            body = Path(f).read_bytes() if f and Path(f).exists() else b""
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(body)
            return
        body = json.dumps(DATA.get(key, {"ok": True})).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        return self._api() if self.path.startswith("/api/") else super().do_GET()

    do_POST = do_PUT = do_DELETE = _api

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
