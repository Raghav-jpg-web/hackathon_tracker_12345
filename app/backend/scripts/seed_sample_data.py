"""Seed script to populate initial sample hackathons for local development."""

from datetime import datetime, timedelta, timezone
import uuid
import sys
import os

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from hackathon_tracker.database.session import init_db, get_session
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.enums import (
    EventStatus,
    ParticipationMode,
    RegistrationStatus,
    VerificationStatus,
)
from hackathon_tracker.services.preferences_service import PreferencesService

def seed():
    init_db()
    db = next(get_session())

    # Ensure owner exists with default preferences
    pref_service = PreferencesService(db)
    owner = pref_service.get_or_create_owner()
    pref_service.get_owner_preferences()
    print(f"Owner initialized: {owner.email}")

    # Check if hackathons already exist
    existing_count = db.query(Hackathon).count()
    if existing_count > 0:
        print(f"Database already contains {existing_count} hackathons. Skipping seed.")
        return

    now = datetime.now(timezone.utc)

    samples = [
        Hackathon(
            id=uuid.uuid4(),
            title="Global AI Agents Hackathon 2026",
            slug="global-ai-agents-hackathon-2026",
            description="Build production-grade autonomous agent systems, multi-agent frameworks, and collaborative AI workflows.",
            organizer="Frontier AI Foundation",
            registration_url="https://devpost.com/hackathons/global-ai-agents",
            event_url="https://aiagents2026.dev",
            registration_opens_at=now - timedelta(days=5),
            registration_deadline=now + timedelta(days=12),
            event_starts_at=now + timedelta(days=15),
            event_ends_at=now + timedelta(days=17),
            is_timezone_known=True,
            timezone="UTC",
            country="United States",
            location="San Francisco / Online",
            participation_mode=ParticipationMode.ONLINE,
            prize_description="$50,000 cash pool + GPU compute credits",
            prize_value_usd=50000.0,
            has_prizes=True,
            themes=["Artificial Intelligence", "Autonomous Agents", "Developer Tools"],
            technologies=["Python", "FastAPI", "Next.js", "OpenAI", "LangChain"],
            min_team_size=1,
            max_team_size=4,
            eligibility_text="Open to developers worldwide aged 18+.",
            registration_status=RegistrationStatus.OPEN,
            event_status=EventStatus.UPCOMING,
            verification_status=VerificationStatus.VERIFIED,
        ),
        Hackathon(
            id=uuid.uuid4(),
            title="Web3 Climate Innovation Challenge",
            slug="web3-climate-innovation-challenge",
            description="Decentralized MRV, transparent carbon credits, and decentralized physical infrastructure networks (DePIN).",
            organizer="Green Chain Alliance",
            registration_url="https://dorahacks.io/hackathon/web3-climate",
            event_url="https://climateweb3.eco",
            registration_opens_at=now - timedelta(days=10),
            registration_deadline=now + timedelta(days=7),
            event_starts_at=now + timedelta(days=9),
            event_ends_at=now + timedelta(days=11),
            is_timezone_known=True,
            timezone="Europe/Berlin",
            country="Germany",
            location="Berlin",
            participation_mode=ParticipationMode.HYBRID,
            prize_description="€35,000 in ecosystem grants",
            prize_value_usd=38000.0,
            has_prizes=True,
            themes=["Web3", "Sustainability", "Climate", "DePIN"],
            technologies=["Solidity", "TypeScript", "React", "Rust"],
            min_team_size=2,
            max_team_size=5,
            eligibility_text="Open to all students and professionals globally.",
            registration_status=RegistrationStatus.OPEN,
            event_status=EventStatus.UPCOMING,
            verification_status=VerificationStatus.VERIFIED,
        ),
        Hackathon(
            id=uuid.uuid4(),
            title="NextGen HealthTech Builders",
            slug="nextgen-healthtech-builders",
            description="Innovating diagnostic tools, patient data privacy, and medical imaging assistants for modern healthcare.",
            organizer="BioMed Innovations",
            registration_url="https://hackerearth.com/challenges/hackathon/healthtech-2026",
            event_url="https://healthtechbuilders.org",
            registration_opens_at=now - timedelta(days=2),
            registration_deadline=now + timedelta(days=18),
            event_starts_at=now + timedelta(days=20),
            event_ends_at=now + timedelta(days=22),
            is_timezone_known=True,
            timezone="Asia/Kolkata",
            country="India",
            location="Bangalore",
            participation_mode=ParticipationMode.OFFLINE,
            prize_description="₹10,00,000 Total Cash Prizes",
            prize_value_usd=12000.0,
            has_prizes=True,
            themes=["HealthTech", "Biotech", "Computer Vision"],
            technologies=["Python", "PyTorch", "React Native", "Docker"],
            min_team_size=1,
            max_team_size=4,
            eligibility_text="Undergraduate and postgraduate students, open track for startups.",
            registration_status=RegistrationStatus.OPEN,
            event_status=EventStatus.UPCOMING,
            verification_status=VerificationStatus.VERIFIED,
        ),
        Hackathon(
            id=uuid.uuid4(),
            title="Open Source Developer Summit Hackathon",
            slug="open-source-developer-summit-hackathon",
            description="Contribute to high-impact open source repositories, create developer productivity tooling, and optimize build systems.",
            organizer="Global Open Collective",
            registration_url="https://mlh.io/seasons/2026/events/open-source-summit",
            event_url="https://oss-summit.dev",
            registration_opens_at=now - timedelta(days=1),
            registration_deadline=now + timedelta(days=3),
            event_starts_at=now + timedelta(days=4),
            event_ends_at=now + timedelta(days=6),
            is_timezone_known=True,
            timezone="UTC",
            country="United Kingdom",
            location="London / Virtual",
            participation_mode=ParticipationMode.ONLINE,
            prize_description="$25,000 + Swag & Fellowships",
            prize_value_usd=25000.0,
            has_prizes=True,
            themes=["Open Source", "DevOps", "Developer Tools"],
            technologies=["Rust", "Go", "TypeScript", "Node.js"],
            min_team_size=1,
            max_team_size=3,
            eligibility_text="Open to anyone contributing to eligible open source projects.",
            registration_status=RegistrationStatus.OPEN,
            event_status=EventStatus.UPCOMING,
            verification_status=VerificationStatus.VERIFIED,
        ),
    ]

    db.add_all(samples)
    db.commit()
    print(f"Successfully seeded {len(samples)} sample hackathons into test.db!")

if __name__ == "__main__":
    seed()
