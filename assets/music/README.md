# Optional background music

No music is bundled (the default style is voice-only, like the reference reel).
To add low-volume music, drop a **royalty-free** track here, e.g. from the YouTube Audio Library
(studio.youtube.com > Audio library, "No attribution required") and either:

- run `python generate.py --music assets/music/your-track.mp3`, or
- set in `config/settings.json`: `"music": {"enabled": true, "file": "assets/music/your-track.mp3", "volume": 0.07}`

Only use tracks you are licensed to use; copyrighted music can get videos muted or blocked.
