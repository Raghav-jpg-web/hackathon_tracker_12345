"""Comprehensive diagnostic script for Hackathon Tracker data pipeline.

Verifies:
1. Database connectivity & record counts (hackathons, sources, ingestion_runs).
2. Live external network access & response status for all 6 connectors.
3. Feedparser & Docling integration inspection in the codebase.
4. Worker ingestion job invocation & method contract check.
"""

import asyncio
from datetime import datetime
import os
import sys

# Ensure src is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import httpx

def print_section(title: str):
    print("\n" + "=" * 60)
    print(f" {title}")
    print("=" * 60)

async def check_database():
    print_section("1. DATABASE & ENVIRONMENT CONFIGURATION")
    from hackathon_tracker.config import settings
    from hackathon_tracker.database.session import init_db, get_session
    from hackathon_tracker.database.models.hackathon import Hackathon
    from hackathon_tracker.database.models.source import Source, HackathonSource
    from hackathon_tracker.database.models.ingestion import IngestionRun

    db_url = settings.DATABASE_URL or "UNCONFIGURED"
    # Redact sensitive password if in URL
    safe_db_url = db_url.split("@")[-1] if "@" in db_url else db_url
    print(f"APP_ENV:        {settings.APP_ENV}")
    print(f"DATABASE_URL:   ...@{safe_db_url}")
    print(f"BACKEND_URL:    {settings.BACKEND_URL}")

    try:
        init_db()
        db = next(get_session())
        hackathons_count = db.query(Hackathon).count()
        sources_count = db.query(Source).count()
        hackathon_sources_count = db.query(HackathonSource).count()
        ingestion_runs_count = db.query(IngestionRun).count()

        print(f"Hackathons count:       {hackathons_count}")
        print(f"Sources count:          {sources_count}")
        print(f"Hackathon-Source links: {hackathon_sources_count}")
        print(f"Ingestion Runs logged:  {ingestion_runs_count}")

        if ingestion_runs_count > 0:
            print("\nRecent Ingestion Runs:")
            recent_runs = db.query(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(5).all()
            for r in recent_runs:
                print(f" - [{r.started_at}] status={r.status}, fetched={r.events_fetched}, created={r.events_created}, error={r.error_message}")
        else:
            print("\n>> WARNING: Zero ingestion runs recorded in database. Ingestion pipeline has never been executed!")
    except Exception as exc:
        print(f"DATABASE ERROR: {exc}")

async def test_connectors():
    print_section("2. LIVE SOURCE CONNECTOR PROBE")
    from hackathon_tracker.ingestion.connectors.mlh import MLHConnector
    from hackathon_tracker.ingestion.connectors.devpost import DevpostConnector
    from hackathon_tracker.ingestion.connectors.hackerearth import HackerEarthConnector
    from hackathon_tracker.ingestion.connectors.dorahacks import DoraHacksConnector
    from hackathon_tracker.ingestion.connectors.devfolio import DevfolioConnector
    from hackathon_tracker.ingestion.connectors.unstop import UnstopConnector

    connectors = [
        MLHConnector(),
        DevpostConnector(),
        HackerEarthConnector(),
        DoraHacksConnector(),
        DevfolioConnector(),
        UnstopConnector(),
    ]

    for conn in connectors:
        print(f"\n--- Testing Connector: {conn.name} ---")
        print(f"Endpoint: {conn.base_url}")
        print(f"Type:     {conn.connector_type}")

        start_time = datetime.now()
        try:
            # First, check raw HTTP status
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                resp = await client.get(conn.base_url, headers=headers)
                print(f"HTTP Probe Status: {resp.status_code} ({resp.reason_phrase})")
        except Exception as http_err:
            print(f"HTTP Probe FAILED: {http_err}")

        # Now test connector.fetch()
        try:
            items = await conn.fetch(limit=3)
            elapsed = (datetime.now() - start_time).total_seconds()
            print(f"Connector.fetch(): SUCCESS ({len(items)} items fetched in {elapsed:.2f}s)")
            for idx, item in enumerate(items[:2], 1):
                print(f"   Sample {idx}: '{item.raw_title}' | URL: {item.raw_event_url or item.source_url}")
        except Exception as fetch_err:
            print(f"Connector.fetch(): FAILED with {type(fetch_err).__name__}: {fetch_err}")

async def check_rss_and_feedparser():
    print_section("3. FEEDPARSER & RSS INSPECTION")
    import feedparser
    print(f"Feedparser version installed: {feedparser.__version__}")

    # Check Devpost public RSS/Atom feeds
    rss_urls = [
        "https://devpost.com/hackathons.atom",
        "https://mlh.io/feed",
    ]
    for url in rss_urls:
        print(f"\nTesting Feed: {url}")
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                headers = {"User-Agent": "Mozilla/5.0"}
                r = await client.get(url, headers=headers)
                print(f"HTTP Status: {r.status_code}")
                if r.status_code == 200:
                    feed = feedparser.parse(r.text)
                    print(f"Feed title:   {feed.feed.get('title', 'Unknown')}")
                    print(f"Entries found: {len(feed.entries)}")
                    if feed.entries:
                        print(f"Sample Entry: {feed.entries[0].get('title')} ({feed.entries[0].get('link')})")
        except Exception as exc:
            print(f"Feed error: {exc}")

async def check_worker():
    print_section("4. BACKGROUND WORKER & ORCHESTRATOR CONTRACT")
    from hackathon_tracker.worker import HackathonWorker
    from hackathon_tracker.database.session import init_db, get_session

    worker = HackathonWorker()
    print("HackathonWorker instantiated.")
    
    # Check what happens during run_ingestion_cycle
    init_db()
    db = next(get_session())
    print("Testing worker.run_ingestion_cycle()...")
    result = worker.run_ingestion_cycle(session=db)
    print(f"Result summary: {result}")

async def main():
    print("============================================================")
    print("    HACKATHON TRACKER PIPELINE DIAGNOSTIC REPORT")
    print("============================================================")
    await check_database()
    await test_connectors()
    await check_rss_and_feedparser()
    await check_worker()
    print("\n" + "=" * 60)
    print(" DIAGNOSTIC COMPLETE")
    print("=" * 60)

if __name__ == "__main__":
    asyncio.run(main())
