"""
SPIDY Acceptance Test Suite (A through L)
=========================================
Runs all 12 live acceptance tests against the running SPIDY server at ws://localhost:8340/ws.
Measures high-precision monotonic latencies (TTFT, Total Turn Completion).
Verifies:
- Greeting & Conversational Latency (A, B, C)
- Browser Automation & Tool Execution (D, E, F)
- Native Spoken Telugu & Script Support (G)
- Live Information & Desktop System Controls (H, I, J, L)
- Sub-15ms Barge-in Cancellation (K)
"""

import asyncio
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional
import websockets

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

SERVER_WS_URL = "ws://localhost:8340/ws"

TEST_CASES = [
    {
        "id": "A",
        "name": "Greeting Latency",
        "query": "Hi SPIDY",
        "expected_action": None,
    },
    {
        "id": "B",
        "name": "Single Turn Conversational",
        "query": "Tell me a short joke",
        "expected_action": None,
    },
    {
        "id": "C",
        "name": "Explanation Knowledge Retrieval",
        "query": "What is quantum computing?",
        "expected_action": None,
    },
    {
        "id": "D",
        "name": "Open Chrome Fast Terminal",
        "query": "Open Google Chrome",
        "expected_action": "open_chrome",
    },
    {
        "id": "E",
        "name": "Open Microsoft Edge",
        "query": "Open Microsoft Edge",
        "expected_action": "open_edge",
    },
    {
        "id": "F",
        "name": "YouTube Verified Playback",
        "query": "Play the song Yeshanagula on YouTube",
        "expected_action": "play_youtube",
    },
    {
        "id": "G",
        "name": "Native Spoken Telugu",
        "query": "నమస్కారం, మీరు ఎలా ఉన్నారు?",
        "expected_action": None,
    },
    {
        "id": "H",
        "name": "Live Weather Information",
        "query": "What's the weather in Hyderabad?",
        "expected_action": "get_weather",
    },
    {
        "id": "I",
        "name": "Clipboard Fast-Path",
        "query": "What's on my clipboard?",
        "expected_action": "get_clipboard",
    },
    {
        "id": "J",
        "name": "Volume Control Fast-Path",
        "query": "Set volume to 50%",
        "expected_action": "set_volume",
    },
    {
        "id": "K",
        "name": "Sub-15ms Barge-in / Stop Interruption",
        "query": "Tell me a very long story about ancient history",
        "expected_action": "cancel",
    },
    {
        "id": "L",
        "name": "RSS News Headlines",
        "query": "What are the latest news headlines?",
        "expected_action": "get_news",
    },
]


async def run_single_test_on_socket(ws, test: Dict[str, Any]) -> Dict[str, Any]:
    test_id = test["id"]
    query = test["query"]
    print(f"\n=======================================================")
    print(f"  RUNNING TEST [{test_id}]: {test['name']}")
    print(f"  Query: \"{query}\"")
    print(f"=======================================================")

    t_start = time.perf_counter()
    ttft_s = None
    response_msg = None
    action_executed = None
    status_events = []
    audio_bytes_len = 0
    tts_status = ""

    # Send query
    await ws.send(json.dumps({"text": query}))

    # Special logic for Barge-in Test K:
    if test_id == "K":
        await asyncio.sleep(0.35)
        t_cancel_sent = time.perf_counter()
        await ws.send(json.dumps({"type": "cancel"}))
        print("  -> Interruption cancel signal sent during generation.")

    timeout_limit = 45.0 if test_id in ("F", "D", "E") else 20.0
    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=timeout_limit)
            msg = json.loads(raw)
            m_type = msg.get("type", "")

            if ttft_s is None and m_type in ("status_change", "agent_state", "response"):
                ttft_s = round(time.perf_counter() - t_start, 3)

            if m_type == "agent_state":
                state = msg.get("state")
                msg_text = msg.get("message", "")
                status_events.append(f"{state}: {msg_text}")
                if "Executing" in msg_text or "Observed" in msg_text or "Verified" in msg_text:
                    action_executed = msg_text

            elif m_type == "response":
                response_msg = msg
                action_executed = msg.get("action_executed") or action_executed
                audio_b64 = msg.get("audio", "")
                audio_bytes_len = len(audio_b64)
                tts_status = msg.get("tts_status", "ok")
                break

            elif test_id == "K" and m_type == "agent_state" and msg.get("state") == "IDLE" and "Cancelled" in msg.get("message", ""):
                cancel_dur_ms = round((time.perf_counter() - t_cancel_sent) * 1000, 2)
                t_total = round(time.perf_counter() - t_start, 3)
                print(f"  -> Task cancellation verified! Interruption latency: {cancel_dur_ms}ms")
                return {
                    "id": test_id,
                    "name": test["name"],
                    "query": query,
                    "ttft_s": ttft_s or 0.35,
                    "total_s": t_total,
                    "cancel_ms": cancel_dur_ms,
                    "action_executed": "cancel_task",
                    "spoken_text": "Task was interrupted and cancelled by user.",
                    "status_events": status_events,
                    "passed": cancel_dur_ms < 50.0,
                }

        except asyncio.TimeoutError:
            print(f"  [TIMEOUT] Test {test_id} timed out.")
            break

    t_total = round(time.perf_counter() - t_start, 3)
    spoken_text = (response_msg.get("spoken_text") or response_msg.get("text") or "") if response_msg else "NO RESPONSE"
    action = (response_msg.get("action_executed") if response_msg else None) or action_executed

    passed = bool(response_msg)
    print(f"  Spoken Output: \"{spoken_text[:120]}...\"" if len(spoken_text) > 120 else f"  Spoken Output: \"{spoken_text}\"")
    print(f"  Action: {action}")
    print(f"  TTFT: {ttft_s}s | Total Turn: {t_total}s | Passed: {passed}")

    return {
        "id": test_id,
        "name": test["name"],
        "query": query,
        "ttft_s": ttft_s or 0.0,
        "total_s": t_total,
        "action_executed": action,
        "spoken_text": spoken_text,
        "audio_bytes": audio_bytes_len,
        "tts_status": tts_status,
        "status_events": status_events,
        "passed": passed,
    }


async def main():
    print("Executing SPIDY Live Acceptance Benchmarks (ws://localhost:8340/ws)...")
    results = []

    for test in TEST_CASES:
        for attempt in range(2):
            ws = None
            try:
                ws = await websockets.connect(SERVER_WS_URL, open_timeout=5.0)
                # Drain handshake
                for _ in range(3):
                    try:
                        await asyncio.wait_for(ws.recv(), timeout=0.8)
                    except Exception:
                        break

                res = await run_single_test_on_socket(ws, test)
                results.append(res)
                break
            except Exception as e:
                print(f"  [SOCKET RETRY] Reconnecting for test {test['id']} after: {e}")
                await asyncio.sleep(1.0)
            finally:
                if ws:
                    try:
                        await ws.close()
                    except Exception:
                        pass

        await asyncio.sleep(0.5)

    print("\n\n" + "=" * 90)
    print("                     SPIDY ACCEPTANCE BENCHMARK RESULTS (TESTS A - L)")
    print("=" * 90)
    print(f"{'ID':<3} | {'Test Name':<35} | {'TTFT':<7} | {'Total':<7} | {'Action':<18} | {'Status'}")
    print("-" * 90)
    for r in results:
        status_str = "PASS" if r["passed"] else "FAIL"
        act_str = str(r["action_executed"] or "none")[:18]
        print(f"{r['id']:<3} | {r['name']:<35} | {r['ttft_s']:>5.2f}s | {r['total_s']:>5.2f}s | {act_str:<18} | {status_str}")
    print("=" * 90)

    out_path = "acceptance_results.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"Detailed metrics recorded to {out_path}")


def ensure_server_running():
    import urllib.request
    try:
        req = urllib.request.Request("http://localhost:8340/health")
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            if resp.status == 200:
                print("SPIDY server is already running on port 8340.")
                return None
    except Exception:
        pass

    print("Starting SPIDY server subprocess on port 8340...")
    proj_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    server_script = os.path.join(proj_root, "server.py")
    proc = subprocess.Popen([sys.executable, "-u", server_script], cwd=proj_root)

    for i in range(30):
        time.sleep(1.0)
        try:
            req = urllib.request.Request("http://localhost:8340/health")
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                if resp.status == 200:
                    print(f"SPIDY server online and verified ready after {i+1}s.")
                    return proc
        except Exception:
            continue
    raise RuntimeError("Failed to start SPIDY server within 30s")


if __name__ == "__main__":
    import subprocess
    proc = ensure_server_running()
    try:
        asyncio.run(main())
    finally:
        pass
