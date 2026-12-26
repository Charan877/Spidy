#!/usr/bin/env python3
"""
SPIDY Voice — Double Clap Trigger
Listens to mic. Detects two claps within 1.2s, min 0.1s apart.
On trigger: runs scripts/launch-session.ps1 then exits.

Adapted from upstream project: https://github.com/Julian-Ivanov/jarvis-voice-assistant (MIT License by Julian Ivanov)
"""

import json
import os
import subprocess
import sys
import time

try:
    import numpy as np
    import sounddevice as sd
except ImportError:
    print("[spidy] Missing dependencies for clap trigger. Please run: pip install sounddevice numpy", flush=True)
    sys.exit(1)

# Load config
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config.json")
config = {}
if os.path.exists(CONFIG_PATH):
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)

WORKSPACE_PATH = config.get("workspace_path", "") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(WORKSPACE_PATH, "scripts", "launch-session.ps1")

SAMPLE_RATE = 44100
BLOCK_SIZE = 1024
THRESHOLD = 0.15       # RMS volume spike threshold — lower = more sensitive
MIN_GAP = 0.1          # Minimum seconds between claps
MAX_GAP = 1.2          # Maximum seconds between claps
COOLDOWN = 3.0         # Seconds to ignore after trigger fires

last_clap_time = 0.0
triggered = False


def audio_callback(indata, frames, time_info, status):
    global last_clap_time, triggered

    if triggered:
        return

    now = time.time()
    rms = float(np.sqrt(np.mean(indata ** 2)))

    if rms > THRESHOLD:
        gap = now - last_clap_time

        if gap >= MIN_GAP:
            if gap <= MAX_GAP and last_clap_time > 0:
                # Second clap — fire trigger and shut down
                print(f"[spidy] Double clap detected! Firing launch script. Shutting down.", flush=True)
                triggered = True
                last_clap_time = 0.0
                subprocess.Popen(["powershell", "-ExecutionPolicy", "Bypass", "-File", SCRIPT_PATH])
            else:
                # First clap
                print(f"[spidy] First clap detected (rms={rms:.3f})", flush=True)
                last_clap_time = now


if __name__ == "__main__":
    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            blocksize=BLOCK_SIZE,
            channels=1,
            dtype="float32",
            callback=audio_callback,
        ):
            print("[spidy] Listening for double clap...", flush=True)
            while not triggered:
                time.sleep(0.1)
            print("[spidy] Trigger fired — stopped listening.", flush=True)
    except Exception as exc:
        print(f"[spidy] Audio input device error: {exc}", flush=True)
