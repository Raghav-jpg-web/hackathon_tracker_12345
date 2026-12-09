"""CLI script to trigger live hackathon ingestion across external sources."""

import contextlib
import logging
import os
import sys

# Ensure src is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_ingestion")

from hackathon_tracker.database.session import init_db, get_session
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.ingestion.orchestrator import IngestionOrchestrator

def main():
    print("=" * 65)
    print("  STARTING LIVE HACKATHON INGESTION (EXTERNAL WEBSITES)")
    print("=" * 65)

    init_db()
    with contextlib.closing(get_session()) as session_gen:
        db = next(session_gen)

        initial_count = db.query(Hackathon).count()
        print(f"\nCurrent hackathons in database before ingestion: {initial_count}")

        orchestrator = IngestionOrchestrator()
        print("\nRunning ingestion pipeline across active connectors:")
        for c in orchestrator.get_default_connectors():
            print(f" - {c.name} ({c.base_url})")

        summaries = orchestrator.run_pipeline(db=db)

        print("\n" + "=" * 65)
        print("  INGESTION RESULTS BY SOURCE")
        print("=" * 65)

        total_fetched = 0
        total_created = 0
        total_updated = 0
        total_duplicates = 0

        for s in summaries:
            print(f"\nSource: {s.source_name}")
            print(f"  Status:    {s.status}")
            print(f"  Fetched:   {s.records_fetched}")
            print(f"  Created:   {s.records_created} new hackathons")
            print(f"  Updated:   {s.records_updated}")
            print(f"  Duplicate: {s.records_duplicate}")
            print(f"  Rejected:  {s.records_rejected}")
            if s.errors:
                print(f"  Errors/Warnings ({len(s.errors)}):")
                for err in s.errors[:3]:
                    print(f"    - {err}")

            total_fetched += s.records_fetched
            total_created += s.records_created
            total_updated += s.records_updated
            total_duplicates += s.records_duplicate

        final_count = db.query(Hackathon).count()
        print("\n" + "=" * 65)
        print("  SUMMARY:")
        print(f"  Total Extracted from Web: {total_fetched}")
        print(f"  New Hackathons Saved:     {total_created}")
        print(f"  Database Total Count:     {final_count} hackathons")
        print("=" * 65)

if __name__ == "__main__":
    main()
