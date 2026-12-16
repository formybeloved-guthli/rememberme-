#!/usr/bin/env python3
"""Terminal truecolor ASCII Spider Lilies with multiple character modes & music."""

import json
import math
import random
import select
import shutil
import signal
import subprocess
import sys
import termios
import time
import tty
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "lily_data.js"
AUDIO_FILE = BASE_DIR / "audio.m4a"
FPS = 20.0

MODES = [
    ("Asterisks", ".:-+*+*#@"),
    ("Pure Stars", "..::++***"),
    ("Classic ASCII", ".:-=+*#%@"),
    ("Blocks", "░░▒▒▓▓███"),
    ("Numbers", "123456789"),
]

LYRICS = [
    (0.17, "Remember me though I have to say goodbye"),
    (6.78, "Remember me, don't let it make you cry"),
    (13.19, "For even if I'm far away, I hold you in my heart"),
    (18.60, "I sing a secret song to you each night we are apart"),
    (25.43, "Remember me though I have to travel far"),
    (31.97, "Remember me each time you hear a sad guitar"),
    (38.76, "Know that I'm with you the only way that I can be"),
    (46.66, "Until you're in my arms again"),
    (53.12, "Remember me"),
    (60.76, ""),
]


def get_lyric(track_t):
    line = ""
    for ts, text in LYRICS:
        if track_t >= ts:
            line = text
        else:
            break
    return line


def load_lily_data():
    text = DATA_FILE.read_text(encoding="utf-8")
    start = text.index("[")
    end = text.rindex("]") + 1
    cells = json.loads(text[start:end])
    return 212, 72, cells


def build_scaled_grid(src_cols, src_rows, raw_cells, avail_cols, avail_rows):
    """Build a crisp, neat terminal-fitted grid using area-averaging."""
    scale = min(avail_cols / src_cols, avail_rows / src_rows)
    if scale >= 1.0:
        draw_cols, draw_rows = src_cols, src_rows
        off_x = (avail_cols - draw_cols) // 2
        off_y = (avail_rows - draw_rows) // 2
        items = []
        for c, r, rr, gg, bb, level in raw_cells:
            seed = ((c * 73856093) ^ (r * 19349663)) & 0xFFFFFFFF
            phase = (seed % 1000) / 1000.0 * math.pi * 2.0
            speed = 1.4 + (seed % 100) / 50.0
            sway_f = max(0.0, 1.0 - r / src_rows) ** 1.35
            items.append((off_x + c, off_y + r, rr, gg, bb, level, phase, speed, sway_f))
        return draw_cols, draw_rows, off_x, off_y, items

    draw_cols = max(1, int(src_cols * scale))
    draw_rows = max(1, int(src_rows * scale))
    off_x = (avail_cols - draw_cols) // 2
    off_y = (avail_rows - draw_rows) // 2

    src_map = {(c, r): (rr, gg, bb, level) for c, r, rr, gg, bb, level in raw_cells}
    items = []
    inv_scale = 1.0 / scale

    for ty in range(draw_rows):
        sy0 = int(ty * inv_scale)
        sy1 = max(sy0 + 1, min(src_rows, int((ty + 1) * inv_scale)))
        for tx in range(draw_cols):
            sx0 = int(tx * inv_scale)
            sx1 = max(sx0 + 1, min(src_cols, int((tx + 1) * inv_scale)))

            tot = (sy1 - sy0) * (sx1 - sx0)
            hits = 0
            sr = sg = sb = sl = 0
            for sy in range(sy0, sy1):
                for sx in range(sx0, sx1):
                    val = src_map.get((sx, sy))
                    if val is not None:
                        hits += 1
                        sr += val[0]
                        sg += val[1]
                        sb += val[2]
                        sl += val[3]

            if hits > 0 and (hits / tot) >= 0.32:
                rr = sr // hits
                gg = sg // hits
                bb = sb // hits
                level = min(9, max(1, round(sl / hits)))
                seed = ((tx * 73856093) ^ (ty * 19349663)) & 0xFFFFFFFF
                phase = (seed % 1000) / 1000.0 * math.pi * 2.0
                speed = 1.4 + (seed % 100) / 50.0
                sway_f = max(0.0, 1.0 - ty / max(1, draw_rows)) ** 1.35
                items.append((off_x + tx, off_y + ty, rr, gg, bb, level, phase, speed, sway_f))

    return draw_cols, draw_rows, off_x, off_y, items


def spawn_ember(draw_cols, draw_rows, off_x, off_y, random_y=False):
    w = random.randint(3, 5)
    h = random.randint(2, 3)
    grid = []
    for dy in range(h):
        for dx in range(w):
            if not ((dx in (0, w - 1)) and (dy in (0, h - 1))) or random.random() > 0.5:
                grid.append((dx, dy, random.randint(6, 9)))
    return {
        "x": off_x + random.uniform(4, max(6, draw_cols - 8)),
        "y": off_y + (random.uniform(0, draw_rows * 0.35) if random_y else random.uniform(draw_rows * 0.25, draw_rows * 0.45)),
        "vx": random.uniform(0.25, 0.65),
        "vy": -random.uniform(0.25, 0.55),
        "life": random.random() if random_y else 0.0,
        "max_life": random.uniform(6.0, 11.0),
        "grid": grid,
    }


def render_frame(t, dt, track_t, items, embers, ramp, mode_name, draw_cols, draw_rows, off_x, off_y, avail_cols, avail_rows):
    pulse = 0.95 + 0.10 * math.sin(t * 3.6)

    buf = {}
    for tx, ty, rr, gg, bb, level, phase, speed, sway_f in items:
        gust = math.sin(t * 0.9 - tx * 0.025 + ty * 0.03) + 0.45 * math.sin(t * 1.8 + tx * 0.04)
        wx = round((0.25 + gust * 0.65) * sway_f)
        nx = tx + wx
        if not (0 <= nx < avail_cols):
            continue
        wave = math.sin(t * speed + phase)
        lvl = level
        if wave > 0.72 and lvl < 9:
            lvl += 1
        elif wave < -0.72 and lvl > 1:
            lvl -= 1

        ch = ramp[lvl - 1]
        boost = pulse * (0.92 + 0.10 * wave)
        cr = min(255, int(rr * boost))
        cg = min(255, int(gg * boost))
        cb = min(255, int(bb * boost))
        buf[(nx, ty)] = (cr, cg, cb, ch)

    for idx, e in enumerate(embers):
        e["life"] += dt
        e["x"] += e["vx"] * dt
        e["y"] += e["vy"] * dt
        if e["life"] >= e["max_life"] or e["y"] < off_y or e["x"] < off_x or e["x"] >= off_x + draw_cols - 2:
            embers[idx] = spawn_ember(draw_cols, draw_rows, off_x, off_y, False)
            continue

        fade = math.sin((e["life"] / e["max_life"]) * math.pi)
        if fade <= 0.08:
            continue

        for j, (dx, dy, elvl) in enumerate(e["grid"]):
            tx = int(e["x"]) + dx
            ty = int(e["y"]) + dy
            if (tx, ty) not in buf and 0 <= tx < avail_cols and 0 <= ty < avail_rows:
                flicker = 0.85 + 0.15 * math.sin(t * 6.0 + idx + j)
                a = min(1.0, fade * flicker)
                buf[(tx, ty)] = (int(255 * a), int(98 * a), int(44 * a), ramp[elvl - 1])

    out = ["\033[H\033[48;2;0;0;0m"]
    for ty in range(avail_rows):
        row_parts = []
        last_color = None
        for tx in range(avail_cols):
            cell = buf.get((tx, ty))
            if cell is None:
                row_parts.append(" ")
            else:
                cr, cg, cb, ch = cell
                ck = (cr, cg, cb)
                if ck != last_color:
                    row_parts.append(f"\033[38;2;{cr};{cg};{cb}m")
                    last_color = ck
                row_parts.append(ch)
        out.append("".join(row_parts))

    lyric = get_lyric(track_t)
    if lyric:
        lyric_pad = lyric[:avail_cols].center(avail_cols)
        out.append(f"\033[48;2;0;0;0m\033[38;2;255;232;214m{lyric_pad}\033[0m")
    else:
        out.append(f"\033[48;2;0;0;0m{' ' * avail_cols}\033[0m")

    status = f" Mode: {mode_name}  |  [m] switch mode  |  [q] quit"
    status = status[:avail_cols].ljust(avail_cols)
    out.append(f"\033[48;2;0;0;0m\033[38;2;120;95;90m{status}\033[0m")
    return "\n".join(out)


def start_audio():
    if not AUDIO_FILE.exists() or not shutil.which("afplay"):
        return None
    return subprocess.Popen(
        ["afplay", str(AUDIO_FILE)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def parse_initial_mode():
    for i, arg in enumerate(sys.argv[1:]):
        if arg == "--mode" and i + 2 < len(sys.argv):
            target = sys.argv[i + 2].lower()
            for idx, (name, _) in enumerate(MODES):
                if target in name.lower():
                    return idx
    return 0


def main():
    mode_idx = parse_initial_mode()
    src_cols, src_rows, raw_cells = load_lily_data()
    audio_proc = None
    old_term = None
    stdin_fd = sys.stdin.fileno() if sys.stdin.isatty() else None

    def cleanup(*_):
        if audio_proc and audio_proc.poll() is None:
            audio_proc.terminate()
            try:
                audio_proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                audio_proc.kill()
        if old_term is not None and stdin_fd is not None:
            termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_term)
        sys.stdout.write("\033[0m\033[?25h\033[?1049l")
        sys.stdout.flush()

    signal.signal(signal.SIGINT, lambda *_: (cleanup(), sys.exit(0)))
    signal.signal(signal.SIGTERM, lambda *_: (cleanup(), sys.exit(0)))

    try:
        if stdin_fd is not None:
            old_term = termios.tcgetattr(stdin_fd)
            tty.setcbreak(stdin_fd)

        sys.stdout.write("\033[?1049h\033[?25l\033[2J")
        sys.stdout.flush()

        audio_proc = start_audio()
        t_start = time.monotonic()
        audio_start_t = t_start
        last_t = t_start
        frame_dt = 1.0 / FPS

        cached_size = None
        scaled = None
        embers = []

        while True:
            now = time.monotonic()
            dt = min(0.05, now - last_t)
            last_t = now
            t = now - t_start

            if audio_proc is not None and audio_proc.poll() is not None:
                audio_proc = start_audio()
                audio_start_t = time.monotonic()

            if stdin_fd is not None and select.select([sys.stdin], [], [], 0)[0]:
                ch = sys.stdin.read(1).lower()
                if ch == "q":
                    break
                elif ch in ("m", " "):
                    mode_idx = (mode_idx + 1) % len(MODES)

            ts = shutil.get_terminal_size((120, 40))
            avail_cols, avail_rows = max(1, ts.columns), max(1, ts.lines - 2)
            if (avail_cols, avail_rows) != cached_size:
                cached_size = (avail_cols, avail_rows)
                scaled = build_scaled_grid(src_cols, src_rows, raw_cells, avail_cols, avail_rows)
                draw_cols, draw_rows, off_x, off_y, _ = scaled
                embers = [spawn_ember(draw_cols, draw_rows, off_x, off_y, True) for _ in range(9)]

            mode_name, ramp = MODES[mode_idx]
            draw_cols, draw_rows, off_x, off_y, items = scaled
            frame = render_frame(
                t, dt, now - audio_start_t, items, embers, ramp, mode_name, draw_cols, draw_rows, off_x, off_y, avail_cols, avail_rows
            )
            sys.stdout.write(frame)
            sys.stdout.flush()

            sleep_for = frame_dt - (time.monotonic() - now)
            if sleep_for > 0:
                time.sleep(sleep_for)
    finally:
        cleanup()


if __name__ == "__main__":
    main()
