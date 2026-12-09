"""Curates the database strictly for India hackathons.

Classifies every record in test.db using IndiaGeoClassifier:
- Standardizes country to "India" and canonicalizes Indian cities.
- Removes non-Indian events so the application showcases only hackathons in India.
"""

import os
import sys

# Ensure src is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from hackathon_tracker.database.session import init_db, get_session
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.social import UserHackathon, MatchResult
from hackathon_tracker.database.models.notification import Notification
from hackathon_tracker.ingestion.geo.india_geo import IndianGeoClassifier


def curate():
    init_db()
    db = next(get_session())

    all_hackathons = db.query(Hackathon).all()
    print(f"Total hackathons inspected: {len(all_hackathons)}")

    kept_count = 0
    removed_count = 0

    for h in all_hackathons:
        geo = IndianGeoClassifier.classify(
            country_str=h.country,
            location_str=h.location,
            title=h.title,
            description=h.description,
            organizer=h.organizer,
            eligibility_text=h.eligibility_text,
        )

        if geo.is_india_based:
            h.country = "India"
            city = geo.detected_city
            if city:
                h.location = f"{city}, India"
            else:
                h.location = "India"
            kept_count += 1
            print(f"  [KEPT] {h.title[:45]} -> {h.location}")
        else:
            # Foreign event - remove from database
            h_id = h.id
            db.query(UserHackathon).filter(UserHackathon.hackathon_id == h_id).delete(synchronize_session=False)
            db.query(MatchResult).filter(MatchResult.hackathon_id == h_id).delete(synchronize_session=False)
            db.query(Notification).filter(Notification.hackathon_id == h_id).delete(synchronize_session=False)
            db.delete(h)
            removed_count += 1

    db.commit()
    print("=" * 60)
    print(f"Curated Database: Kept {kept_count} India hackathons | Removed {removed_count} foreign events")
    print("=" * 60)


if __name__ == "__main__":
    curate()
