import os
import logging
import asyncio
from datetime import datetime
from typing import Dict, Any, List
from fastapi import HTTPException
from bson import ObjectId
from data_connectors.mongo_service import MongoDBService
from utils.excel_to_db import process_excel_to_travel_plans
from utils.translation_layer import translate_excel_to_leads
from automation_service.automation_service import lead_automation_service
from utils.genai_services import instructor_client
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
import json
import re

def clean_text(text):
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r'[^a-z0-9\s]', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text

class TravelProductClassifier:
    def __init__(self, intent_defs, threshold=1):
        self.intent_defs = intent_defs
        self.threshold = threshold

    def extract_text(self, product: dict) -> str:
        if not isinstance(product, dict):
            return ""
            
        texts = []

        # 1. Basic product info
        texts.append(product.get("product_title") or "")
        texts.append(product.get("product_name") or "")
        texts.append(product.get("product_title_description") or "")

        # 2. Static Core Info
        static_core = product.get("static_core") or {}
        
        # Itinerary
        for day in (static_core.get("itinerary") or []):
            texts.append(day.get("title") or "")
            texts.append(day.get("description") or "")
            for s in (day.get("excursion_sightseeing") or []):
                texts.append(s.get("title") or "")
                texts.append(s.get("description") or "")
        
        # Inclusions/Exclusions
        texts.append(" ".join(static_core.get("inclusions") or []))
        texts.append(" ".join(static_core.get("exclusions") or []))

        # 3. Customization Info

        customization = product.get("customization") or {}
        
        # Customized Itinerary
        for day in (customization.get("customized_itinerary") or []):
            texts.append(day.get("title") or "")
            texts.append(day.get("description") or "")
        
        # Addons and modifications
        texts.append(" ".join(customization.get("sightseeing_addons") or []))
        texts.append(" ".join(customization.get("free_day_modification") or []))

        # Join all with spaces and clean
        combined_text = " ".join([str(t) for t in texts if t])
        return clean_text(combined_text)

    def rule_based_tagging(self, text: str) -> dict:
        scores = {}

        for intent, keywords in self.intent_defs.items():
            score = 0
            for kw in keywords:
                cleaned_kw = clean_text(kw)
                if cleaned_kw and cleaned_kw in text:
                    score += 1

            if score > 0:
                scores[intent] = score

        return scores

    def get_precomputed_intents(self, scores: dict) -> list:
        return [
            intent for intent, score in scores.items()
            if score >= self.threshold
        ]

    def classify(self, product: dict) -> dict:
        text = self.extract_text(product)
        scores = self.rule_based_tagging(text)
        intents = self.get_precomputed_intents(scores)

        return {
            "intents": intents,
            "scores": scores,
            "text_sample": text[:300]  # helpful for debugging
        }