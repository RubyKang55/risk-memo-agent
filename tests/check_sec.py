"""SEC connection check: python -m tests.check_sec

Tries a few header styles against one SEC URL (about 5 requests, 2 s apart)
and reports which ones the SEC accepts.
"""
import time
import urllib.request

import requests

from config import SEC_USER_AGENT

URL = "https://data.sec.gov/submissions/CIK0000320193.json"


def variants():
    ua = SEC_USER_AGENT
    yield "A current (name + email)", {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}
    yield "B + Host and Accept", {"User-Agent": ua, "Accept-Encoding": "gzip, deflate",
                                  "Accept": "application/json", "Host": "data.sec.gov"}
    yield "C project name first", {"User-Agent": f"RiskAgentResearch {ua}",
                                   "Accept-Encoding": "gzip, deflate", "Host": "data.sec.gov"}


def title(text):
    i = text.find("SEC.gov |")
    return text[i:i + 70].split(" html")[0] if i >= 0 else text[:70]


def main():
    name_part = SEC_USER_AGENT.split("@")[0].rsplit(" ", 1)[0] if SEC_USER_AGENT else ""
    print(f"User-Agent loaded: {'yes' if '@' in SEC_USER_AGENT else 'NO'} (name: {name_part!r})\n")
    for label, headers in variants():
        try:
            r = requests.get(URL, headers=headers, timeout=30)
            print(f"{r.status_code}  requests  {label}" + ("" if r.ok else f"   -> {title(r.text)}"))
        except Exception as e:
            print(f"ERR  requests  {label}: {e}")
        time.sleep(2)
    # Same request through Python's built-in urllib (different client fingerprint)
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": SEC_USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"{r.status}  urllib    D built-in client")
    except urllib.error.HTTPError as e:
        print(f"{e.code}  urllib    D built-in client   -> {title(e.read().decode('utf-8', 'ignore'))}")
    except Exception as e:
        print(f"ERR  urllib    D built-in client: {e}")
    print("\nPaste this output into the chat.")


if __name__ == "__main__":
    main()
