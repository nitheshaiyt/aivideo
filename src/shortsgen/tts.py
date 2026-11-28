"""Free voiceover with Microsoft Edge neural voices (edge-tts) + word timings.

Word timings come from edge-tts WordBoundary events; if a voice/service returns none we fall back to
faster-whisper word timestamps (runs on CPU, free)."""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import time
from pathlib import Path

import edge_tts

log = logging.getLogger("shortsgen.tts")


def ffprobe_duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


async def _synth(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> list[dict]:
    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    words = []
    with open(out_mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append({"word": chunk["text"], "start": start, "end": start + chunk["duration"] / 1e7})
    return words


_whisper_model = None


def _whisper_words(audio: Path) -> list[dict]:
    global _whisper_model
    from faster_whisper import WhisperModel
    if _whisper_model is None:
        _whisper_model = WhisperModel("base.en", device="cpu", compute_type="int8")
    segs, _ = _whisper_model.transcribe(str(audio), word_timestamps=True, language="en")
    out = []
    for s in segs:
        for w in s.words or []:
            out.append({"word": w.word.strip(), "start": w.start, "end": w.end})
    return out


def synthesize(text: str, out_mp3: Path, voice: str, rate: str = "+0%", pitch: str = "+0Hz",
               retries: int = 4) -> dict:
    """Returns {"path", "duration", "words": [{word,start,end}]}"""
    out_mp3 = Path(out_mp3)
    last = None
    for attempt in range(retries):
        try:
            words = asyncio.run(_synth(text, voice, rate, pitch, out_mp3))
            if out_mp3.stat().st_size < 1000:
                raise RuntimeError("edge-tts returned no audio")
            dur = ffprobe_duration(out_mp3)
            if not words:
                log.warning("No word boundaries from edge-tts; using faster-whisper for timings")
                words = _whisper_words(out_mp3)
            return {"path": str(out_mp3), "duration": dur, "words": words}
        except Exception as e:
            last = e
            log.warning("TTS attempt %d failed: %s", attempt + 1, e)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"TTS failed after {retries} attempts: {last}")


def list_voices(lang_prefix: str = "en-") -> list[str]:
    voices = asyncio.run(edge_tts.list_voices())
    return sorted(v["ShortName"] for v in voices if v["ShortName"].startswith(lang_prefix))


if __name__ == "__main__":
    print(json.dumps(list_voices(), indent=1))
