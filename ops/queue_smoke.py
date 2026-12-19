"""Verify a real managed-worker roundtrip without consuming Groq quota or modifying an order."""
import json
import os
import time
from urllib.request import urlopen, Request

def main():
    url = os.environ["O2C_PUBLIC_ORIGIN"].rstrip("/") + "/internal/jobs/tick?probe="
    headers = {"Authorization":"Bearer "+os.environ["CRON_SECRET"],"User-Agent":"HarborPointRelease/1"}
    with urlopen(Request(url+"new",headers=headers),timeout=40) as resp:
        token = json.load(resp)["probe"]
    for _ in range(24):
        with urlopen(Request(url+token,headers=headers),timeout=20) as resp:
            if json.load(resp)["state"]=="done":
                print("Managed worker roundtrip passed.")
                return
        time.sleep(5)
    raise SystemExit("Probe was submitted but the worker did not commit completion.")

if __name__ == "__main__":
    main()
