"""One-command pipeline to fetch ESPN league/schedule data and rebuild dashboard_data.js."""

import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))


def run_step(label, script_name):
    """Run a pipeline script from ROOT and print elapsed time."""
    path = os.path.join(ROOT, script_name)
    print(f"\n=== {label} ({script_name}) ===", flush=True)
    t0 = time.time()
    subprocess.run([sys.executable, path], cwd=ROOT, check=True)
    print(f"Done: {script_name} in {time.time() - t0:.1f}s", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Fetch latest ESPN league + NBA schedule and refresh the dashboard.")
    parser.add_argument("--skip-league", action="store_true", help="Skip fetch_league.py")
    parser.add_argument("--skip-schedule", action="store_true", help="Skip fetch_schedule.py")
    parser.add_argument("--local-only", action="store_true", help="Skip all network fetches and only run refresh_dashboard.py")
    args = parser.parse_args()

    t_start = time.time()
    if not args.local_only and not args.skip_league:
        run_step("1/3 Fetch ESPN League & Players", "fetch_league.py")
    if not args.local_only and not args.skip_schedule:
        run_step("2/3 Fetch NBA Schedule", "fetch_schedule.py")
    run_step("3/3 Rebuild Dashboard Data", "refresh_dashboard.py")
    print(f"\nAll done in {time.time() - t_start:.1f}s.")


if __name__ == "__main__":
    main()
