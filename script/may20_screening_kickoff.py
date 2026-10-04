#!/usr/bin/env python3
"""Minimal trainer: two official (start) commands, no force_play_on, no ball probes."""
from __future__ import annotations

import argparse
import re
import socket
import time


def recv_some(sock: socket.socket, timeout: float) -> str:
    sock.settimeout(timeout)
    chunks = []
    end = time.time() + timeout
    while time.time() < end:
        try:
            data = sock.recv(65536)
        except socket.timeout:
            break
        if not data:
            break
        chunks.append(data)
        if b")" in data:
            break
    return b"".join(chunks).decode("utf-8", "replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True, help="trainer/coach port")
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    logf = open(args.log, "a", encoding="utf-8")

    def log(msg: str) -> None:
        line = f"trainer: [safe_kickoff] {msg}"
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect((args.host, args.port))
    sock.sendall(b"(init (version 15))\n")
    hello = recv_some(sock, 5.0)
    log(f"armed init_reply={hello[:120]!r} protocol=(start) expected_start_count=2 probe=off")
    sock.sendall(b"(ear on)\n")
    time.sleep(0.2)

    buf = ""
    starts_sent = 0
    first_play_on = False
    half_seen = False
    last_mode = ""
    deadline = time.time() + 900
    last_start_t = 0.0

    while time.time() < deadline and starts_sent < 2:
        try:
            sock.settimeout(1.0)
            data = sock.recv(65536)
        except socket.timeout:
            data = b""
        if data:
            buf += data.decode("utf-8", "replace")
        modes = re.findall(r"\((playmode|play_mode) ([^)]+)\)", buf)
        if not modes:
            modes = re.findall(r"\(see_global \d+ \(([^ )]+)\)", buf)
            if modes:
                modes = [("playmode", m) for m in modes[-1:]]
        if modes:
            last_mode = modes[-1][1] if isinstance(modes[-1], tuple) else str(modes[-1])
        # keep buffer bounded
        if len(buf) > 2_000_000:
            buf = buf[-500_000:]

        now = time.time()
        ready_first = starts_sent == 0 and (now - last_start_t) > 2.0
        ready_second = starts_sent == 1 and half_seen and (now - last_start_t) > 2.0
        if "time_over" in buf:
            log("normal_time_over")
            break
        if "time_off" in last_mode or "half_time" in buf or re.search(r"playmode time_off", buf):
            if starts_sent == 1:
                half_seen = True
        if "play_on" in buf and starts_sent == 1:
            first_play_on = True
        if ready_first or ready_second:
            sock.sendall(b"(start)\n")
            starts_sent += 1
            last_start_t = now
            reason = "first_half_start" if starts_sent == 1 else "second_half_start"
            log(f"sent_command=(start) reason={reason} ok=true")
        time.sleep(0.05)

    log(f"helper_done starts_sent={starts_sent}")
    sock.close()
    logf.close()
    return 0 if starts_sent >= 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
