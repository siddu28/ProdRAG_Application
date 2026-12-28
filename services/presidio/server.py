"""Loopback-only identifier scanning. No runtime model downloads or request logging."""
import re
import spacy
from fastapi import FastAPI
from pydantic import BaseModel, Field
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry, Pattern, PatternRecognizer
from presidio_analyzer.nlp_engine import SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer, IbanRecognizer, InAadhaarRecognizer, InPanRecognizer,
    PhoneRecognizer, UsSsnRecognizer,
)
from presidio_anonymizer import AnonymizerEngine

nlp = SpacyNlpEngine()
nlp.nlp = {"en": spacy.blank("en")}
registry = RecognizerRegistry(recognizers=[
    CreditCardRecognizer(), IbanRecognizer(), InAadhaarRecognizer(), InPanRecognizer(),
    PhoneRecognizer(supported_regions=("IN", "US", "GB")), UsSsnRecognizer(),
    PatternRecognizer(supported_entity="EMAIL_ADDRESS", patterns=[
        Pattern("email", r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b", .9)]),
])
analyzer = AnalyzerEngine(nlp_engine=nlp, registry=registry)
anonymizer = AnonymizerEngine()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class Batch(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=64)


def protect(text):
    # Every configured identifier contains a digit or an @ sign.
    if not re.search(r"[\d@]", text):
        return text
    hits = analyzer.analyze(text=text, language="en", score_threshold=.35)
    return anonymizer.anonymize(text=text, analyzer_results=hits).text if hits else text


@app.get("/health")
def health():
    return {"ready": True}


@app.post("/protect")
def scan(batch: Batch):
    return [protect(text) for text in batch.texts]
