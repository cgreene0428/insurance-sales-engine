"""Builds the object graph from settings (one place, so tests can swap parts)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from .aircall import AircallAPI
from .config import Mapping, Settings
from .consent_review import (
    ClaudeConsentClassifier,
    ConsentReview,
    DeepgramTranscriber,
    ScriptedConsentClassifier,
)
from .extraction import ClaudeExtractor, Extractor, ScriptedExtractor
from .hubspot import FakeHubSpot, GuardedHubSpot, HubSpotREST
from .outbound import Outbound
from .processor import InboundProcessor
from .quote_notice import QuoteSentNotice
from .research import (
    FemaNfhlProvider,
    HTTPAgentProvider,
    ResearchProvider,
    ResearchService,
)
from .store import Store


@dataclass
class App:
    settings: Settings
    mapping: Mapping
    store: Store
    hs: GuardedHubSpot
    processor: InboundProcessor
    research: ResearchService
    outbound: Outbound
    notice: QuoteSentNotice
    consent_review: ConsentReview


def build(settings: Settings | None = None, mapping: Mapping | None = None, store: Store | None = None,
          hubspot: Any = None, extractor: Extractor | None = None,
          providers: list[ResearchProvider] | None = None, aircall: Any = None,
          consent_classifier: Any = None, transcriber: Any = None) -> App:
    settings = settings or Settings.from_env()
    blockers = settings.production_blockers()
    if blockers:
        raise RuntimeError("live mode refused: " + "; ".join(blockers))
    mapping = mapping or Mapping.load()
    if settings.mode == "live" and not (mapping.contact.get("approved_consent_labels") or settings.approved_consent_form_ids):
        raise RuntimeError("live mode refused: no approved consent wording or form configured")
    store = store or Store(settings.database_path)
    if hubspot is None:
        hubspot = HubSpotREST(settings.hubspot_access_token, settings.hubspot_base_url) \
            if settings.hubspot_access_token else FakeHubSpot()
    contact_allow = [c.strip() for c in os.environ.get("QR_TEST_CONTACT_ALLOWLIST", "").split(",") if c.strip()]
    hs = GuardedHubSpot(hubspot, store, settings.mode, settings.test_deal_allowlist, contact_allow)
    if extractor is None:
        extractor = ClaudeExtractor(settings, mapping) if settings.extraction_enabled else ScriptedExtractor()
    if providers is None:
        providers = []
        if os.environ.get("QR_ENABLE_FEMA_RESEARCH", "").lower() == "true":
            providers.append(FemaNfhlProvider())
        if os.environ.get("QR_RESEARCH_AGENT_URL"):
            providers.append(HTTPAgentProvider(os.environ["QR_RESEARCH_AGENT_URL"],
                                               os.environ.get("QR_RESEARCH_AGENT_TOKEN"),
                                               {f for f, v in mapping.fields.items() if v.get("researchable")}))
    outbound = Outbound(hs, store, settings, mapping)
    research = ResearchService(hs, store, settings, mapping, providers, outbound)
    processor = InboundProcessor(hs, store, settings, mapping, extractor)
    notice = QuoteSentNotice(hs, store, settings, mapping)
    if aircall is None and settings.aircall_api_id and settings.aircall_api_token:
        aircall = AircallAPI(settings.aircall_api_id, settings.aircall_api_token)
    if consent_classifier is None:
        consent_classifier = ClaudeConsentClassifier(settings) if settings.extraction_enabled \
            else ScriptedConsentClassifier()
    if transcriber is None and settings.transcription_source == "deepgram" and settings.deepgram_api_key:
        transcriber = DeepgramTranscriber(settings.deepgram_api_key, settings.deepgram_model)
    review = ConsentReview(hs, store, settings, mapping, aircall, consent_classifier, transcriber)
    return App(settings, mapping, store, hs, processor, research, outbound, notice, review)
