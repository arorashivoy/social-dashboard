#!/usr/bin/env python3
"""Burn word-by-word captions into a vertical clip (the style of the GTA 6 samples).

Style: bold Liberation Sans Narrow, one word at a time at the bottom, the key word in yellow,
the hook at the top in two lines (second line yellow), and a green pop-up for a reward.

Used by server.py (the reel pipeline). It also works alone:
    burnin.py SRC.mp4 PLAN.json DST.mp4
PLAN.json: {"hook": ["LINE 1", "LINE 2"], "hook_start": 2.4,
            "phrases": [[start, end, "TEXT", key_word_index], ...], "pops": [[start, end, "TEXT"], ...]}
Times are clip seconds. The text of the clip record is data. This file never runs it.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

Y = r"{\c&H00FFFF&}"      # yellow (BGR)
W = r"{\c&HFFFFFF&}"
HDR = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Cap,Liberation Sans Narrow,128,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,10,0,2,40,40,170,1
Style: Hook,Liberation Sans Narrow,112,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,10,0,8,40,40,150,1
Style: Pop,Liberation Sans Narrow,84,&H00FFFFFF,&H00FFFFFF,&H004BB81F,&H004BB81F,1,0,0,0,100,100,1,0,3,30,0,5,40,40,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
BAD_WORDS = {"fuck", "fucking", "shit", "bitch", "cunt", "dick", "asshole", "nigger", "nigga", "faggot", "slut", "whore"}
MAX_PHRASES, MAX_WORDS = 10, 8
GOAL_KINDS = ("goal",)


class BurnError(Exception):
    pass


# ---------------------------------------------------------------- the clip record (MP4 tags)

def read_tags(path):
    """The clip record in the MP4 comment tag (clipping.short/1), or None."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags=comment", "-of", "default=nw=1:nk=1", str(path)],
                       capture_output=True, text=True, timeout=60)
    try:
        rec = json.loads(r.stdout.strip())
    except ValueError:
        return None
    return rec if isinstance(rec, dict) and str(rec.get("schema", "")).startswith("clipping.short/") else None


def already_burned(path, tags):
    """True if the file has captions in the picture: a _captioned file, a record that says so, or the clip tool's subtitles."""
    if Path(path).stem.endswith("_captioned"):
        return True
    f = (tags or {}).get("features") or []
    return bool((tags or {}).get("burned_captions") or "subtitles" in f or "captions" in f)


def timed_items(tags):
    """The dialogue and on-screen text that are inside the clip and have a time (rev 2 records). Data only."""
    out = []
    for kind in ("dialogue", "onscreen_text"):
        for x in (tags or {}).get(kind) or []:
            if isinstance(x, dict) and x.get("in_clip") and isinstance(x.get("clip_t"), (int, float)) and str(x.get("text", "")).strip():
                out.append({"t": round(float(x["clip_t"]), 1), "kind": kind, "who": str(x.get("speaker") or x.get("kind") or "")[:30],
                            "text": str(x["text"]).strip()[:200]})
    return sorted(out, key=lambda i: i["t"])


# ---------------------------------------------------------------- the plan

def clean_word(w):
    return re.sub(r"[^\w$&%'’.,!?:+\-/…]", "", w, flags=re.U)


def split_hook(text):
    """Two balanced lines from the hook text, upper case. The second line is yellow."""
    words = [clean_word(w) for w in str(text).upper().split()]
    words = [w for w in words if w][:8] or ["GTA"]
    if len(words) == 1:
        return [words[0], ""]
    best = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
    return [" ".join(words[:best]), " ".join(words[best:])]


def hook_start(tags):
    """The clip tool burns a title card into the first seconds. The top hook starts after it."""
    h = (tags or {}).get("hook") or {}
    if h.get("on_screen") and "title_card" in ((tags or {}).get("features") or []):
        return float(h.get("seconds") or 2.4)
    return 0.0


def pops_from_rewards(tags, duration, start_floor=0.0):
    """A green pop-up for a reward with an amount. A goal is not a payout, and an unconfirmed counter line is left out."""
    out = []
    for r in (tags or {}).get("rewards") or []:
        if not isinstance(r, dict) or not isinstance(r.get("amount"), (int, float)) or r["amount"] <= 0:
            continue
        kind = str(r.get("kind", ""))
        if kind in GOAL_KINDS or "counter" in kind or "goal" in str(r.get("note", "")).lower():
            continue
        label = "STASH" if "stash" in kind else "REWARD"
        s = max(start_floor, float(r.get("from_clip_t") or 0))
        if s < duration - 1:
            out.append([round(s, 1), round(min(s + 4.0, duration - 0.5), 1), f"{label} ${int(r['amount']):,}"])
        break
    return out


def validate_phrases(raw, duration, floor):
    """Clean the phrases that the model wrote. Return a sorted list without overlaps, or raise BurnError."""
    out = []
    for p in raw if isinstance(raw, list) else []:
        try:
            s, e = float(p["start"]), float(p["end"])
            words = [clean_word(w) for w in str(p["text"]).upper().split()]
        except (KeyError, TypeError, ValueError):
            continue
        words = [w for w in words if w]
        if not words or len(words) > MAX_WORDS or any(re.sub(r"\W", "", w.lower()) in BAD_WORDS for w in words):
            continue
        if not (0 <= s < e <= duration + 0.01) or e - s < 0.5 * len(words) * 0.5:
            continue
        k = p.get("key")
        k = k if isinstance(k, int) and 0 <= k < len(words) else len(words) - 1
        out.append([max(s, floor), min(e, duration - 0.2), " ".join(words), k])
    out.sort(key=lambda p: p[0])
    clean = []
    for p in out:
        if clean and p[0] < clean[-1][1] + 0.1:
            p[0] = clean[-1][1] + 0.1
        if p[1] - p[0] >= 0.5:
            clean.append(p)
    clean = clean[:MAX_PHRASES]
    if not clean:
        raise BurnError("The model gave no usable caption phrases.")
    return clean


# ---------------------------------------------------------------- the subtitle file and the render

def t(x):
    x = max(0, x)
    return f"{int(x // 3600)}:{int(x % 3600 // 60):02d}:{x % 60:05.2f}"


def build_ass(plan):
    h1, h2 = (plan["hook"] + [""])[:2]
    hs = float(plan.get("hook_start", 0))
    ev = [f"Dialogue: 1,{t(hs)},{t(hs + 3.4)},Hook,,0,0,0,,{{\\fad(0,300)\\fscx118\\fscy118\\t(0,120,\\fscx100\\fscy100)}}{W}{h1}"
          + (f"\\N{Y}{h2}" if h2 else "")]
    for s, e, text, k in plan["phrases"]:
        words = text.split()
        step = min(0.55, (e - s) / len(words))
        for i, w in enumerate(words):
            a = s + i * step
            b = (s + (i + 1) * step) if i < len(words) - 1 else e
            ev.append(f"Dialogue: 0,{t(a)},{t(b)},Cap,,0,0,0,,{{\\fscx120\\fscy120\\t(0,90,\\fscx100\\fscy100)}}{Y if i == k else W}{w}")
    for s, e, text in plan.get("pops") or []:
        ev.append(f"Dialogue: 2,{t(s)},{t(e)},Pop,,0,0,0,,{{\\pos(540,1430)\\fad(150,250)\\fscx80\\fscy80\\t(0,160,\\fscx100\\fscy100)}}{text}")
    return HDR + "\n".join(ev) + "\n"


def render(src, dst, plan, tags, on_progress=None, timeout=1800):
    """Write dst (an .mp4) with the captions in the picture. The tags of src are copied and get a burned_captions field.
    src is never changed. dst is written to a .part file first."""
    src, dst = Path(src), Path(dst)
    part = dst.with_name(dst.stem + ".part.mp4")
    ass = dst.with_name(dst.stem + ".part.ass")
    ass.write_text(build_ass(plan), encoding="utf-8")
    rec = dict(tags or {})
    rec["burned_captions"] = {"style": "word-by-word", "hook": " ".join(plan["hook"]).strip(), "phrases": len(plan["phrases"]),
                              "reward_popup": bool(plan.get("pops")), "source_file": src.name}
    dur = float(rec.get("seconds") or 0) or None
    cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-y", "-progress", "pipe:1", "-nostats", "-i", str(src),
           "-vf", f"ass={ass}", "-map_metadata", "0", "-metadata", "comment=" + json.dumps(rec, ensure_ascii=False, separators=(",", ":")),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "copy",
           "-movflags", "+faststart", str(part)]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        err = []
        import threading
        threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True).start()
        for line in p.stdout:
            m = re.match(r"out_time_us=(\d+)", line)
            if m and dur and on_progress:
                on_progress(min(99, int(int(m.group(1)) / 1e6 / dur * 100)))
        rc = p.wait(timeout=timeout)
        if rc != 0 or not part.is_file() or part.stat().st_size < 1000:
            raise BurnError("ffmpeg failed: " + ("".join(err)[-300:] or f"exit {rc}"))
        os.replace(part, dst)
    except subprocess.TimeoutExpired:
        p.kill()
        raise BurnError("The render took too long.") from None
    finally:
        part.unlink(missing_ok=True)
        ass.unlink(missing_ok=True)
    return dst


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    src, plan_file, dst = sys.argv[1:]
    render(src, dst, json.load(open(plan_file)), read_tags(src) or {}, on_progress=lambda n: print(f"{n}%", end="\r"))
    print("written", dst)
