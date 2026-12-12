"""Post this GitHub job's status and the end of its log to the database (table ops_log), so runs can be checked without GitHub.
    python report_job.py <log file> [<log file> …]      (env: SUPABASE_SERVICE_KEY, JOB_NAME, JOB_STATUS + GitHub's own variables)"""
import json, os, sys, urllib.request
from pathlib import Path

key = os.environ.get("SUPABASE_SERVICE_KEY", "")
if not key: print("no database key – not reported"); sys.exit(0)
cfg = json.loads(Path(__file__).with_name("config.json").read_text(encoding="utf-8"))
url = (os.environ.get("SUPABASE_URL") or cfg.get("supabase_url") or "").rstrip("/")
tail = ""
for f in sys.argv[1:]:
    try: tail += f"---- {f}\n" + Path(f).read_text(encoding="utf-8", errors="replace")[-(14000 if "probe" in f else 6000):] + "\n"
    except Exception: pass
row = {"run_id": int(os.environ.get("GITHUB_RUN_ID", "0") or 0), "run_attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", "1") or 1),
       "workflow": os.environ.get("GITHUB_WORKFLOW", ""), "job": os.environ.get("JOB_NAME", ""), "status": os.environ.get("JOB_STATUS", ""),
       "mode": os.environ.get("MODE", ""), "sha": os.environ.get("GITHUB_SHA", "")[:12], "log_tail": tail[-20000:]}
try:
    req = urllib.request.Request(url + "/rest/v1/ops_log", data=json.dumps(row).encode(), method="POST",
                                 headers={"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json", "Prefer": "return=minimal"})
    urllib.request.urlopen(req, timeout=30); print("reported", row["job"], row["status"])
except Exception as e:
    print("report failed:", e)
