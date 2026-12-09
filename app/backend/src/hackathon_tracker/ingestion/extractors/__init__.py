"""Extractors package."""

from hackathon_tracker.ingestion.extractors.base import BaseExtractor
from hackathon_tracker.ingestion.extractors.docling_extractor import DoclingDocumentExtractor

__all__ = ["BaseExtractor", "DoclingDocumentExtractor"]
