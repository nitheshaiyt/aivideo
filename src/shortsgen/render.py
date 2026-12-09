"""FFmpeg renderer: Ken Burns shots with hard cuts, narration/SFX/music mix, burned ASS captions."""
from __future__ import annotations

import logging
import math
import random
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from .config import FONTS_DIR

log = logging.getLogger("shortsgen.render")
SR = 44100


MOTIONS = ["zoom_in", "pan_right", "zoom_out", "pan_up", "pan_left", "pan_down"]


def run(cmd: list[str], cwd: Path | None = None) -> None:
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({res.returncode}): {' '.join(cmd[:8])}...\n{res.stderr[-2500:]}")


def _zoompan_expr(motion: str, n: int) -> tuple[str, str, str]:
    p = f"(on/{max(1, n - 1)})"
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if motion == "zoom_in":
        return f"1.0+0.14*{p}", cx, cy
    if motion == "zoom_out":
        return f"1.14-0.14*{p}", cx, cy
    if motion == "punch_in":
        return f"1.22+0.08*{p}", cx, cy
    if motion == "pan_right":
        return "1.15", f"(iw-iw/zoom)*{p}", cy
    if motion == "pan_left":
        return "1.15", f"(iw-iw/zoom)*(1-{p})", cy
    if motion == "pan_up":
        return "1.15", cx, f"(ih-ih/zoom)*(1-{p})"
    if motion == "pan_down":
        return "1.15", cx, f"(ih-ih/zoom)*{p}"
    return "1.0", cx, cy


def render_shot(image: Path, out: Path, frames: int, motion: str, w: int, h: int, fps: int, scale: int = 2) -> Path:
    big = out.with_suffix(".src.jpg")
    if not big.exists():
        Image.open(image).convert("RGB").resize((w * scale, h * scale), Image.LANCZOS).save(big, quality=94)
    z, x, y = _zoompan_expr(motion, frames)
    vf = (f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps},"
          f"setsar=1,format=yuv420p")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(big), "-vf", vf, "-frames:v", str(frames),
         "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-an", str(out)])
    return out


def plan_shots(scenes: list[dict], fps: int, max_shot: float, seed: int) -> list[dict]:
    """Split each scene into 1+ shots so cuts land every ~3-6 s (hard cuts)."""
    rnd = random.Random(seed)
    shots = []
    m_i = rnd.randrange(len(MOTIONS))
    for si, sc in enumerate(scenes):
        total = sc["frames"]
        n = max(1, math.ceil(total / (max_shot * fps)))
        base = total // n
        for k in range(n):
            f = base + (1 if k < total - base * n else 0)
            motion = MOTIONS[m_i % len(MOTIONS)] if k == 0 else rnd.choice(["punch_in", "pan_left", "pan_right"])
            m_i += 1
            shots.append({"scene": si, "image": sc["image"], "frames": f, "motion": motion})
    return shots


# ------------------------------------------------------------------ main
def render_video(scenes: list[dict], ass_path: Path, out_path: Path, workdir: Path, w: int, h: int, fps: int,
                 settings: dict, music_file: str | None = None, sfx: bool = False, seed: int = 0,
                 workers: int = 4, video_raw: Path | None = None, extras: dict | None = None) -> Path:
    """scenes: [{image, audio, frames}] where frames already include the inter-scene gap."""
    workdir = Path(workdir)
    shots_dir = workdir / "shots"
    shots_dir.mkdir(parents=True, exist_ok=True)

    # 1) audio: each scene padded to exactly frames/fps so A/V stay in sync
    wavs = []
    for i, sc in enumerate(scenes):
        dur = sc["frames"] / fps
        wav = workdir / f"aud_{i:03d}.wav"
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", sc["audio"], "-af", f"apad=whole_dur={dur:.4f}",
             "-t", f"{dur:.4f}", "-ar", str(SR), "-ac", "1", str(wav)])
        wavs.append(wav)
    (workdir / "audio_list.txt").write_text("".join(f"file '{p.name}'\n" for p in wavs))
    narration = workdir / "narration.wav"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "audio_list.txt",
         "-c", "copy", narration.name], cwd=workdir)
    total = sum(sc["frames"] for sc in scenes) / fps

    # 2) shots (Ken Burns, hard cuts) - skipped when an animated video was already rendered
    if video_raw is not None:
        return _finish(scenes, ass_path, out_path, workdir, fps, settings, music_file, sfx, narration, total, Path(video_raw),
                       extras={"size": (w, h), **(extras or {})})
    shots = plan_shots(scenes, fps, settings.get("max_shot_seconds", 5.5), seed)
    log.info("Rendering %d shots for %d scenes (%.1fs)", len(shots), len(scenes), total)

    def job(i_shot):
        i, s = i_shot
        return render_shot(Path(s["image"]), shots_dir / f"shot_{i:03d}.mp4", s["frames"], s["motion"], w, h, fps)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        shot_files = list(ex.map(job, enumerate(shots)))
    (workdir / "shots_list.txt").write_text("".join(f"file 'shots/{p.name}'\n" for p in shot_files))
    video_raw = workdir / "video_raw.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "shots_list.txt",
         "-c", "copy", video_raw.name], cwd=workdir)
    return _finish(scenes, ass_path, out_path, workdir, fps, settings, music_file, sfx, narration, total, video_raw,
                   extras={"size": (w, h), **(extras or {})})


def _windows(scenes: list[dict], fps: int, pred) -> list[tuple[float, float]]:
    """Merged [start, end] time windows of the scenes matching pred (scene lengths = frames / fps)."""
    out, t = [], 0.0
    for sc in scenes:
        d = sc.get("frames", 0) / fps
        if pred(sc):
            if out and abs(out[-1][1] - t) < 0.05:
                out[-1] = (out[-1][0], t + d)
            else:
                out.append((t, t + d))
        t += d
    return out


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019").replace("%", "\\%")


def _finish(scenes, ass_path, out_path, workdir, fps, settings, music_file, sfx, narration, total, video_raw,
            extras: dict | None = None):
    """Mix narration + ducked background music + timed SFX, burn captions + watermark, 0.2 s fades."""
    from . import audio as A
    ex = extras or {}
    fade = float(settings.get("fade_seconds", 0.2))
    # --- music: user CC0 track or original synth for the mood
    mcfg = settings.get("music", {})
    mus_path = None
    if music_file:
        mus_path = Path(music_file).resolve()
    elif mcfg.get("enabled", True):
        mood = ex.get("mood") or "curious"
        mus_path = A.user_track(mood)
        if mus_path is None:
            mus_path = A.write_wav(Path(workdir).resolve() / "music.wav", A.synth_music(total, mood, seed=ex.get("seed", 0)))
            log.info("Background music: original synth (%s)", mood)
    # --- sfx: events from the animation (pops, whooshes, ticks, dings) or plain whooshes at cuts
    sfx_path = None
    events = ex.get("sfx_events")
    if events is None and sfx:
        events, t = [], 0.0
        for sc in scenes[:-1]:
            t += sc["frames"] / fps
            events.append((t, "whoosh"))
    if events and (sfx or settings.get("sfx", {}).get("enabled", True)):
        sfx_path = A.write_wav(workdir / "sfx.wav", A.build_sfx(events, total, settings.get("sfx", {}).get("volume", 1.0)))

    inputs = ["-i", narration.name]
    # voice mastering (free "broadcast" chain): rumble cut, a touch of warmth + presence, de-ess, gentle 3:1
    # compression, then EBU R128 loudness for YouTube (-14 LUFS). settings.voice_master=false -> plain loudnorm.
    vm = settings.get("voice_master", True)
    chain = ("highpass=f=75,equalizer=f=180:t=q:w=1.1:g=1.5,equalizer=f=3200:t=q:w=1.2:g=2.2,"
             "equalizer=f=7500:t=q:w=1.5:g=-1.2,deesser=i=0.35:m=0.5:f=0.5,"
             "acompressor=threshold=0.09:ratio=3:attack=8:release=160:makeup=1.6:knee=4,") if vm else ""
    filters = [f"[0:a]{chain}loudnorm=I=-14:TP=-1.5:LRA=9,aresample=44100,asplit=2[nar][key]"]
    mix = ["[nar]"]
    idx = 1
    if sfx_path:
        inputs += ["-i", sfx_path.name]
        filters.append(f"[{idx}:a]aresample=44100[sfx]")
        mix.append("[sfx]")
        idx += 1
    if mus_path:
        vol = mcfg.get("volume", 0.16)
        inputs += ["-stream_loop", "-1", "-i", str(mus_path)]
        # duck the music hard while the narrator speaks so it never competes with the voice
        filters.append(f"[{idx}:a]aresample=44100,volume={vol},atrim=0:{total:.3f}[m0]")
        filters.append("[m0][key]sidechaincompress=threshold=0.015:ratio=10:attack=15:release=350:makeup=1[mus]")
        mix.append("[mus]")
        idx += 1
    else:
        filters[0] = filters[0].replace(",asplit=2[nar][key]", "[nar]")
    afade = f"afade=t=in:st=0:d={fade},afade=t=out:st={max(0, total - fade):.3f}:d={fade}"
    if len(mix) > 1:
        filters.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.89:level=false,{afade}[aout]")
    else:
        filters.append(f"[nar]{afade}[aout]")
    audio_mix = workdir / "audio_mix.m4a"
    amix_cmd = lambda fl: ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(fl),  # noqa: E731
                           "-map", "[aout]", "-t", f"{total:.3f}", "-ac", "2", "-c:a", "aac", "-b:a", "192k", audio_mix.name]
    try:
        run(amix_cmd(filters), cwd=workdir)
    except Exception as e:                       # an ffmpeg build without a mastering filter -> plain chain
        if not chain:
            raise
        log.warning("voice mastering failed (%s) - plain loudness only", str(e)[:120])
        run(amix_cmd([filters[0].replace(chain, "")] + filters[1:]), cwd=workdir)

    # --- final: captions + watermark + fades
    ass_local = workdir / "captions.ass"
    if Path(ass_path).resolve() != ass_local.resolve():
        shutil.copy(ass_path, ass_local)
    fonts_local = workdir / "fonts"
    if not fonts_local.exists():
        shutil.copytree(FONTS_DIR, fonts_local)
    vf = ["ass=captions.ass:fontsdir=fonts"]
    wm = settings.get("watermark", {})
    if wm.get("enabled", True) and wm.get("text", "NidhiVerse Simplified"):
        W, H = ex.get("size", (1080, 1920))
        port = H > W
        fs = int(min(W, H) * (0.032 if port else 0.028))
        x = f"{W * 0.05:.0f}" if port else f"w-tw-{W * 0.025:.0f}"
        y = f"{H * 0.112:.0f}" if port else f"h-th-{H * 0.045:.0f}"     # 9:16: below the scene label pill
        op = float(wm.get("opacity", 0.38))
        base = (f"drawtext=fontfile=fonts/{wm.get('font', 'Poppins-ExtraBold.ttf')}:text='{_esc(wm.get('text', 'NidhiVerse Simplified'))}'"
                f":fontsize={fs}:fontcolor=white@{op}")
        shadow = f":shadowcolor=black@{op * 0.6:.2f}:shadowx=2:shadowy=2"
        # fix-8b: framed photo cards reach up under the top-left watermark (9:16) - during those scenes the watermark
        # moves into the free band at the bottom-left and gets a soft dark halo + outline so it stays readable.
        photo = _windows(scenes, fps, lambda sc: (sc.get("anim") or {}).get("type") == "photo") if port else []
        if photo:
            en = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in photo)
            vf.append(f"{base}{shadow}:x={x}:y={y}:enable='not({en})'")
            yb = f"h-th-{H * 0.035:.0f}"
            readable = base.replace(f"fontcolor=white@{op}", f"fontcolor=white@{max(op, 0.85):.2f}")
            vf.append(f"{readable}:borderw=3:bordercolor=black@0.45:shadowcolor=black@0.6:shadowx=3:shadowy=3"
                      f":x={W * 0.05:.0f}:y={yb}:enable='{en}'")
        else:
            vf.append(f"{base}{shadow}:x={x}:y={y}")
    grade = settings.get("grade", {"saturation": 1.07, "contrast": 1.03, "sharpen": 0.35})
    if grade:                                    # light finishing grade + crisp lines (cheap: one pass, no LUT files)
        vf.append(f"eq=saturation={float(grade.get('saturation', 1.07)):.3f}:contrast={float(grade.get('contrast', 1.03)):.3f}")
        if float(grade.get("sharpen", 0)) > 0:
            vf.append(f"unsharp=5:5:{float(grade['sharpen']):.2f}:5:5:0")
    vf.append(f"fade=t=in:st=0:d={fade},fade=t=out:st={max(0, total - fade):.3f}:d={fade}")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video_raw.resolve()), "-i", audio_mix.name,
         "-vf", ",".join(vf), "-map", "0:v", "-map", "1:a",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M",
         "-profile:v", "high", "-pix_fmt", "yuv420p",
         "-r", str(fps), "-c:a", "copy", "-movflags", "+faststart", "-shortest", "final.mp4"], cwd=workdir)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(workdir / "final.mp4", out_path)
    return out_path
