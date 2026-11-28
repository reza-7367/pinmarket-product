#!/usr/bin/env python3
"""F1 Stage 6 / B10: clock-skew check between THIS host (run it on the application host) and the PostgreSQL server.

    python clock_check.py [--max-skew 1.0] [--samples 7]      (libpq environment variables select the server: PGHOST, PGPORT, PGUSER, PGDATABASE ...)

It samples the database clock with round-trip compensation (midpoint of the local send/receive times), reports the median skew and the
round trip, and exits 3 when |skew| exceeds the limit (default 1 s; signed commands tolerate 30 s of issuance skew, but a tighter limit keeps key
windows meaningful). It also prints the host's time-sync status when `chronyc` or `timedatectl` exist. Read-only; no secrets are used or printed.
"""
import argparse
import os
import shutil
import statistics
import subprocess
import sys
import time


def sample(psql):
    t0 = time.time()
    proc = subprocess.run([psql, "-X", "-q", "-At", "-c", "SELECT extract(epoch FROM clock_timestamp())"], capture_output=True, text=True)
    t1 = time.time()
    if proc.returncode != 0:
        raise SystemExit("psql failed: " + proc.stderr.strip())
    db = float(proc.stdout.strip())
    return db - (t0 + t1) / 2.0, t1 - t0


def sync_status():
    out = []
    for cmd in (["chronyc", "tracking"], ["timedatectl", "show", "-p", "NTPSynchronized", "-p", "Timezone"]):
        if shutil.which(cmd[0]):
            proc = subprocess.run(cmd, capture_output=True, text=True)
            out.append(f"$ {' '.join(cmd)}\n{proc.stdout.strip() or proc.stderr.strip()}")
    return "\n".join(out) or "(no chronyc/timedatectl on this host: confirm NTP synchronisation with the platform tooling)"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-skew", type=float, default=1.0)
    ap.add_argument("--samples", type=int, default=7)
    ap.add_argument("--psql", default=os.environ.get("PSQL", "psql"))
    args = ap.parse_args(argv)
    runs = [sample(args.psql) for _ in range(max(1, args.samples))]
    skew = statistics.median(s for s, _ in runs)
    rtt = statistics.median(r for _, r in runs)
    print(f"samples={len(runs)} median_skew_s={skew:+.4f} median_round_trip_s={rtt:.4f} limit_s={args.max_skew}")
    print(sync_status())
    if abs(skew) > args.max_skew:
        print(f"CLOCK CHECK FAILED: |{skew:+.3f}| s exceeds {args.max_skew} s", file=sys.stderr)
        return 3
    print("CLOCK CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
