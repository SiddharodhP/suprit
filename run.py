"""
GenomePredict India - single-command launcher.

    python run.py

Starts the backend and serves the website at http://127.0.0.1:8000
It refuses to start if the processing pipeline has not been run yet, so the
site can never display anything that was not computed from the real dataset.
"""

import os
import socket
import sys
import threading
import webbrowser

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
PROCESSED = os.path.join(PROJECT_ROOT, "dataset", "processed")
DB = os.path.join(PROCESSED, "variants.db")
STATS = os.path.join(PROCESSED, "variant_statistics.json")

# 0.0.0.0 lets other devices on the same network open the site.
# Set GP_HOST=127.0.0.1 to keep it on this PC only.
HOST = os.environ.get("GP_HOST", "0.0.0.0")
PORT = 8000


def lan_ip() -> str:
    """This PC's address on the current network ("" if it has none)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))     # picks a route; sends nothing
            return s.getsockname()[0]
        except OSError:
            return ""


def main() -> int:
    missing = [p for p in (DB, STATS) if not os.path.exists(p)]
    if missing:
        print("ERROR: the processed dataset is missing:")
        for p in missing:
            print("   -", os.path.relpath(p, PROJECT_ROOT))
        print()
        print("Run the processing pipeline first:")
        print("   python -I src/data_processing/process_vcf.py")
        return 1

    sys.path.insert(0, PROJECT_ROOT)

    try:
        from src.api.app import app
    except ImportError as exc:
        print(f"ERROR: could not import the backend ({exc}).")
        print("Install the one dependency with:  pip install flask")
        return 1

    url = f"http://127.0.0.1:{PORT}"
    shared = f"http://{lan_ip()}:{PORT}" if HOST == "0.0.0.0" and lan_ip() else ""
    print("=" * 64)
    print("  GenomePredict India - Indian Genomic Variant Analysis Platform")
    print("=" * 64)
    print(f"  Website  : {url}")
    if shared:
        print(f"  Teammates: {shared}  (same Wi-Fi or hotspot)")
    print(f"  Database : {os.path.getsize(DB) / 1e6:,.0f} MB")
    print("  Stop     : press Ctrl+C in this window")
    print("=" * 64)
    print()

    # Open the browser a moment after the server starts accepting connections.
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    app.run(host=HOST, port=PORT, debug=False, threaded=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
