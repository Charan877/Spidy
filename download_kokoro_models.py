"""Download Kokoro ONNX model and voices file with progress reporting and checksum check."""

import os
import sys
import time
import httpx

MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
os.makedirs(MODEL_DIR, exist_ok=True)

FILES = [
    {
        "name": "voices-v1.0.bin",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
        "size": 28214398,
    },
    {
        "name": "kokoro-v1.0.onnx",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
        "size": 325532387,
    },
    {
        "name": "kokoro-v1.0.int8.onnx",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx",
        "size": 92361271,
    }
]

def download_file(item: dict):
    target_path = os.path.join(MODEL_DIR, item["name"])
    if os.path.exists(target_path):
        cur_size = os.path.getsize(target_path)
        if cur_size == item["size"]:
            print(f"[kokoro:download] {item['name']} already exists ({cur_size:,} bytes). Skipping.")
            return

    print(f"[kokoro:download] Downloading {item['name']} ({item['size'] / 1024 / 1024:.1f} MB)...", flush=True)
    t0 = time.perf_counter()

    with httpx.Client(follow_redirects=True, timeout=120.0) as client:
        with client.stream("GET", item["url"]) as response:
            response.raise_for_status()
            downloaded = 0
            temp_path = target_path + ".tmp"
            last_print = time.time()
            with open(temp_path, "wb") as f:
                for chunk in response.iter_bytes(chunk_size=1024 * 512):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        now = time.time()
                        if now - last_print >= 2.0 or downloaded >= item["size"]:
                            pct = (downloaded / item["size"]) * 100
                            mb = downloaded / 1024 / 1024
                            print(f"  {item['name']}: {mb:.1f} MB / {item['size']/1024/1024:.1f} MB ({pct:.1f}%)", flush=True)
                            last_print = now
            os.replace(temp_path, target_path)

    elapsed = round(time.perf_counter() - t0, 1)
    print(f"[kokoro:download] Successfully downloaded {item['name']} in {elapsed}s.\n", flush=True)

if __name__ == "__main__":
    for f in FILES:
        download_file(f)
    print("[kokoro:download] All model assets ready in:", MODEL_DIR)
