import sys
import os
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from intent_router import intent_router
from speech_normalizer import classify_user_request
from agent_controller import AutonomousAgentController
from conversation_manager import conversation_manager

queries = [
    "hello",
    "hey spidy",
    "good morning",
    "what is the time",
    "open notepad",
    "set volume to 50%",
    "close the first one",
    "explain what machine learning is",
]

print("=== BASELINE LATENCY BENCHMARK ===")
for q in queries:
    t0 = time.perf_counter()
    dec = intent_router.route(q)
    cat = classify_user_request(q)
    det = AutonomousAgentController.match_deterministic_intent(q)
    resolved, bindings = conversation_manager.resolve_references("benchmark_session", q)
    t1 = time.perf_counter()
    dur_ms = (t1 - t0) * 1000.0
    print(f"[{dur_ms:6.2f} ms] Query: '{q:35}' -> route={dec.route_type.value:15} intent={dec.intent:20} det_match={str(bool(det)):5} resolved='{resolved}'")
