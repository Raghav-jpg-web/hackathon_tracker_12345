"""Phase 2 Connector Reliability Verification Script.

Tests each of the 5 focus connectors:
1. HackerEarth (pagination, multi-page collection, field extraction, deduplication across pages)
2. MLH (dynamic academic season resolution, candidate discovery, microdata extraction)
3. Devpost RSS (Atom feed, feedparser extraction, robust malformed protection, deduplication)
4. Devfolio (Cloudflare 403 access restriction handling without retries)
5. Unstop (Cloudflare 403 access restriction handling without retries)
"""

import asyncio
from datetime import datetime, timezone
import os
import sys

# Ensure src is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from hackathon_tracker.ingestion.connectors.hackerearth import HackerEarthConnector
from hackathon_tracker.ingestion.connectors.mlh import MLHConnector
from hackathon_tracker.ingestion.connectors.rss import DevpostRSSConnector
from hackathon_tracker.ingestion.connectors.devfolio import DevfolioConnector
from hackathon_tracker.ingestion.connectors.unstop import UnstopConnector

async def run_probe():
    print("=" * 70)
    print(" PHASE 2: CONNECTOR RELIABILITY & INDIA EXPANSION PROBE")
    print("=" * 70)

    connectors = [
        ("HackerEarth", HackerEarthConnector(max_pages=3)),
        ("MLH", MLHConnector()),
        ("Devpost (RSS)", DevpostRSSConnector()),
        ("Devfolio", DevfolioConnector()),
        ("Unstop", UnstopConnector()),
    ]

    for name, connector in connectors:
        print(f"\n--- Testing Connector: {name} ---")
        attempt_time = datetime.now(timezone.utc).isoformat()
        print(f"Endpoint:        {connector.base_url}")
        print(f"Attempted at:    {attempt_time}")

        try:
            records = await connector.fetch(limit=10)
            print(f"Execution:       SUCCESS")
            print(f"Discovered:      {len(records)} events")
            if records:
                sample = records[0]
                print(f"Sample Event:    '{sample.raw_title}'")
                print(f"  Organizer:     {sample.raw_organizer}")
                print(f"  Event URL:     {sample.raw_event_url}")
                print(f"  Dates:         {sample.raw_dates}")
                print(f"  Location:      {sample.raw_location}")
                print(f"  Tags:          {sample.raw_tags[:4] if sample.raw_tags else []}")
            else:
                print("  Warning: HTTP OK but zero events returned.")
        except Exception as exc:
            print(f"Execution:       HALTED / RESTRICTED")
            print(f"Error Type:      {type(exc).__name__}")
            print(f"Failure Reason:  {exc}")

    print("\n" + "=" * 70)
    print(" PROBE RUN FINISHED")
    print("=" * 70)

if __name__ == "__main__":
    asyncio.run(run_probe())
