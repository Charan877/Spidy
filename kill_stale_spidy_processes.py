"""
Safely terminates any existing SPIDY_VOICE server or desktop companion processes.
Does NOT terminate unrelated Python or system processes.
"""

import os
import sys

def terminate_stale_spidy():
    my_pid = os.getpid()
    if sys.platform != "win32":
        return

    import subprocess
    try:
        # Query python processes via PowerShell with command line filter
        ps_cmd = (
            "Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%'\" | "
            "Where-Object { $_.CommandLine -match 'server\\.py' -or $_.CommandLine -match 'desktop_companion' } | "
            "Select-Object -ExpandProperty ProcessId"
        )
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps_cmd], text=True)
        pids = [int(p.strip()) for p in out.splitlines() if p.strip().isdigit()]
        for pid in pids:
            if pid != my_pid:
                try:
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    print(f"[spidy:cleanup] Terminated stale SPIDY process PID {pid}")
                except Exception as e:
                    print(f"[spidy:cleanup] Could not kill PID {pid}: {e}")
    except Exception as exc:
        print(f"[spidy:cleanup] Error enumerating stale processes: {exc}")

if __name__ == "__main__":
    terminate_stale_spidy()
