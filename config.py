"""Configuration for the ESPN Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT         port the API listens on (default 8000)
    ESPN_PROXY   optional proxy URL for every request, e.g. http://user:pass@host:port.
                 No proxy is needed: ESPN answers your own connection (default: none)
    CACHE        0 fetches anew on every call (default 1: an answer is kept in memory for
                 a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

ESPN_PROXY = os.environ.get("ESPN_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
ESPN_EXIT = ESPN_PROXY      # the exit every session leaves through: your proxy, or direct
ESPN_INJURY_LONG_NOTES = True
ESPN_PAST_SALARIES = True
MAX_RETRIES = 3
RETRY_BACKOFF = 2
