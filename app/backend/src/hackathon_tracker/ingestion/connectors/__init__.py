"""Connectors package for external hackathon platforms."""

from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.connectors.devfolio import DevfolioConnector
from hackathon_tracker.ingestion.connectors.devpost import DevpostConnector
from hackathon_tracker.ingestion.connectors.dorahacks import DoraHacksConnector
from hackathon_tracker.ingestion.connectors.hackerearth import HackerEarthConnector
from hackathon_tracker.ingestion.connectors.mlh import MLHConnector
from hackathon_tracker.ingestion.connectors.mock import MockConnector
from hackathon_tracker.ingestion.connectors.rss import DevpostRSSConnector
from hackathon_tracker.ingestion.connectors.unstop import UnstopConnector

__all__ = [
    "BaseConnector",
    "MockConnector",
    "MLHConnector",
    "DevpostConnector",
    "DevpostRSSConnector",
    "HackerEarthConnector",
    "DoraHacksConnector",
    "DevfolioConnector",
    "UnstopConnector",
]
