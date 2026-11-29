"""Free voiceover with Microsoft Edge neural voices (edge-tts) + word timings.

Word timings come from edge-tts WordBoundary events; if a voice/service returns none we fall back to
faster-whisper word timestamps (runs on CPU, free)."""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
import os
import random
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
    # decode with ffmpeg ourselves: faster-whisper's PyAV decoder breaks with newer `av` releases
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(audio), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                         check=True, capture_output=True).stdout
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    segs, _ = _whisper_model.transcribe(pcm, word_timestamps=True, language="en")
    out = []
    for s in segs:
        for w in s.words or []:
            out.append({"word": w.word.strip(), "start": float(w.start), "end": float(w.end)})
    return out


# similar-sounding fallbacks when a voice keeps failing ("No audio was received" = service hiccup/throttle)
FALLBACK_VOICES = {
    "male": ["en-US-AndrewNeural", "en-US-BrianNeural", "en-US-GuyNeural", "en-US-ChristopherNeural", "en-GB-RyanNeural"],
    "female": ["en-US-AvaNeural", "en-US-EmmaNeural", "en-US-JennyNeural", "en-US-AriaNeural", "en-GB-SoniaNeural"],
}
_FEMALE = ("Ava", "Emma", "Jenny", "Aria", "Sonia", "Michelle", "Ana", "Libby", "Natasha", "Neerja")
_DEAD: set[str] = set()          # voices that failed every try this run -> skip straight to a fallback next time


# ---------------------------------------------------------------- offline fallbacks (never fail a video on TTS)
PIPER_VOICES = {"male": "en_US-ryan-medium", "female": "en_US-amy-medium"}
PIPER_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/{lang}/{loc}/{name}/{q}/{file}"
_EDGE_DOWN = {"flag": False}     # edge-tts failed completely once this run -> later lines go straight offline


def _rate_factor(rate: str) -> float:
    try:
        return 1 + float(str(rate).strip().rstrip("%")) / 100.0
    except ValueError:
        return 1.0


def _models_dir() -> Path:
    from .config import DATA_DIR
    d = Path(os.getenv("PIPER_DIR") or (DATA_DIR / "tts-models"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _piper_model(name: str) -> Path:
    loc, rest = name.split("-", 1)
    vname, q = rest.rsplit("-", 1)
    d = _models_dir()
    onnx = d / f"{name}.onnx"
    for f in (f"{name}.onnx", f"{name}.onnx.json"):
        dst = d / f
        if dst.exists() and dst.stat().st_size > 1000:
            continue
        import requests
        url = PIPER_URL.format(lang=loc.split("_")[0], loc=loc, name=vname, q=q, file=f)
        log.info("Downloading Piper voice %s", f)
        with requests.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            tmp = dst.with_suffix(dst.suffix + ".part")
            with open(tmp, "wb") as fh:
                for chunk in r.iter_content(1 << 20):
                    fh.write(chunk)
            tmp.replace(dst)
    return onnx


def _to_mp3(wav: Path, out_mp3: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-ar", "44100", "-ac", "1",
                    "-b:a", "128k", str(out_mp3)], check=True)


def _piper(text: str, out_mp3: Path, voice: str, rate: str) -> str:
    import wave
    from piper import PiperVoice
    gender = "female" if any(n in voice for n in _FEMALE) else "male"
    name = os.getenv("PIPER_VOICE_" + gender.upper()) or PIPER_VOICES[gender]
    pv = PiperVoice.load(str(_piper_model(name)))
    wav = out_mp3.with_suffix(".piper.wav")
    cfg = None
    try:
        from piper import SynthesisConfig
        cfg = SynthesisConfig(length_scale=1.0 / max(0.7, min(1.4, _rate_factor(rate))))
    except Exception:
        pass
    with wave.open(str(wav), "wb") as w:
        if cfg is not None:
            pv.synthesize_wav(text, w, syn_config=cfg)
        else:
            pv.synthesize_wav(text, w)
    _to_mp3(wav, out_mp3)
    wav.unlink(missing_ok=True)
    return f"piper:{name}"


def _espeak(text: str, out_mp3: Path, voice: str, rate: str) -> str:
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        raise RuntimeError("espeak-ng not installed")
    v = "en-us+f3" if any(n in voice for n in _FEMALE) else "en-us+m3"
    wav = out_mp3.with_suffix(".espeak.wav")
    subprocess.run([exe, "-v", v, "-s", str(int(165 * _rate_factor(rate))), "-w", str(wav), text], check=True,
                   capture_output=True)
    _to_mp3(wav, out_mp3)
    wav.unlink(missing_ok=True)
    return f"espeak:{v}"


def offline_synthesize(text: str, out_mp3: Path, voice: str, rate: str = "+0%") -> dict:
    """Piper (neural, offline) -> espeak-ng (robotic, always available). Word timings from faster-whisper."""
    out_mp3 = Path(out_mp3)
    errs = []
    for eng in (_piper, _espeak):
        try:
            used = eng(text, out_mp3, voice, rate)
            if out_mp3.stat().st_size < 500:
                raise RuntimeError("empty audio")
            dur = ffprobe_duration(out_mp3)
            try:
                words = _whisper_words(out_mp3)
            except Exception as e:
                log.warning("whisper timings failed (%s); spreading words evenly", e)
                words = []
            if not words:
                toks = text.split()
                step = dur / max(1, len(toks))
                words = [{"word": w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(toks)]
            log.warning("TTS offline fallback used: %s", used)
            return {"path": str(out_mp3), "duration": dur, "words": words, "voice": used}
        except Exception as e:
            errs.append(f"{getattr(eng, '__name__', eng)}: {str(e)[:160]}")
            log.warning("offline TTS %s failed: %s", getattr(eng, "__name__", eng), str(e)[:200])
    raise RuntimeError("offline TTS failed: " + " | ".join(errs))


def voice_chain(voice: str) -> list[str]:
    env = [v.strip() for v in os.getenv("TTS_FALLBACK_VOICES", "").split(",") if v.strip()]
    gender = "female" if any(n in voice for n in _FEMALE) else "male"
    chain = [voice] + env + FALLBACK_VOICES[gender]
    out = []
    for v in chain:
        if v not in out:
            out.append(v)
    return [v for v in out if v not in _DEAD] or out


def synthesize(text: str, out_mp3: Path, voice: str, rate: str = "+0%", pitch: str = "+0Hz",
               retries: int = 4) -> dict:
    """Returns {"path", "duration", "words": [{word,start,end}], "voice"}.
    Per voice: `retries` tries with exponential backoff + jitter (2, 4, 8, 16 s ...); the last try of each voice
    resets rate/pitch (some SSML prosody values make the service return nothing). Then the next similar voice."""
    out_mp3 = Path(out_mp3)
    last = None
    offline_ok = os.getenv("TTS_OFFLINE_FALLBACK", "1").lower() not in ("0", "false", "no")
    if (_EDGE_DOWN["flag"] or os.getenv("TTS_ENGINE", "").lower() == "offline") and offline_ok:
        return offline_synthesize(text, out_mp3, voice, rate)
    voices = voice_chain(voice)[: max(1, int(os.getenv("TTS_MAX_VOICES", "3")))]
    for vi, v in enumerate(voices):
        for attempt in range(retries):
            r, p = (rate, pitch) if attempt < retries - 1 or retries == 1 else ("+0%", "+0Hz")
            try:
                out_mp3.unlink(missing_ok=True)
                words = asyncio.run(_synth(text, v, r, p, out_mp3))
                if not out_mp3.exists() or out_mp3.stat().st_size < 1000:
                    raise RuntimeError("edge-tts returned no audio")
                dur = ffprobe_duration(out_mp3)
                if not words:
                    log.warning("No word boundaries from edge-tts; using faster-whisper for timings")
                    words = _whisper_words(out_mp3)
                if v != voice:
                    log.warning("TTS used fallback voice %s (wanted %s)", v, voice)
                return {"path": str(out_mp3), "duration": dur, "words": words, "voice": v}
            except Exception as e:
                last = e
                wait = min(30.0, 2.0 * 2 ** attempt) + random.uniform(0, 1.5)
                log.warning("TTS %s attempt %d/%d failed: %s (retry in %.0fs)", v, attempt + 1, retries,
                            str(e)[:160], wait)
                if attempt < retries - 1 or vi < len(voices) - 1:
                    time.sleep(wait)
        if v != voice:
            _DEAD.add(v)
        elif vi == 0:
            _DEAD.add(v)
    if offline_ok:
        log.warning("edge-tts failed with %s (%s) - switching to offline TTS for the rest of this run", voices, last)
        _EDGE_DOWN["flag"] = True
        return offline_synthesize(text, out_mp3, voice, rate)
    raise RuntimeError(f"TTS failed with voices {voices} after {retries} tries each: {last}")


def list_voices(lang_prefix: str = "en-") -> list[str]:
    voices = asyncio.run(edge_tts.list_voices())
    return sorted(v["ShortName"] for v in voices if v["ShortName"].startswith(lang_prefix))


if __name__ == "__main__":
    print(json.dumps(list_voices(), indent=1))
