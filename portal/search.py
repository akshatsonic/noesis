"""Grounded, extractive answers over the tenant's effective source claims.

This first search experience deliberately presents source assertions verbatim;
no generative language model is needed to inspect and exercise the full path.
"""
from dataclasses import dataclass
import re

from .graph import GraphStore
from .ingestion import vector_search


@dataclass(frozen=True)
class SearchResult:
    claims: tuple
    passages: tuple
    unresolved: tuple
    vector_warning: str = ''

    @property
    def abstained(self):
        return not self.claims and not self.passages


def _tokens(text):
    return set(re.findall(r'[\w]+', text.casefold())) - {
        'a', 'an', 'the', 'what', 'which', 'is', 'are', 'does', 'do', 'of', 'to',
        'in', 'and', 'how', 'can', 'i', 'for', 'with', 'it', 'on', 'show', 'me',
    }


def search(tenant, question):
    """Retrieve evidence, then expand one graph hop through reviewed entities.

    A whole-tenant scan is suitable for the skeleton dataset. Quality thresholds
    and a scalable candidate index remain part of the evaluation milestone.
    """
    from .governance import effective_claims

    question = question.strip()
    if not question or len(question) > 1000:
        raise ValueError('Enter a question of 1 to 1000 characters.')
    store = GraphStore()
    raw = store.all_claims(tenant)
    effective = list(effective_claims(tenant, raw, include_excluded=True))
    terms = _tokens(question)
    warning = ''
    try:
        vectors = vector_search(tenant, question)
    except (RuntimeError, PermissionError, ValueError):
        vectors = []
        warning = 'Vector retrieval is unavailable. Results use text matching and graph relationships.'
    similarities = {entry.anchor: score for score, entry in vectors}

    def score(claim):
        text = ' '.join((claim.statement.subject, claim.statement.predicate,
                         claim.statement.object, claim.evidence.text))
        lexical = len(terms & _tokens(text)) / max(1, len(terms))
        similarity = similarities.get(claim.evidence.anchor, 0)
        return lexical + max(0, similarity) if lexical or similarity >= .65 else 0

    # Excluded evidence can never re-enter an answer via the vector fallback.
    excluded = {'rejected', 'suppressed', 'conflicting', 'unresolved'}
    ranked = sorted(((score(c), c) for c in effective), key=lambda pair: pair[0], reverse=True)
    seeds = [c for rank, c in ranked if rank > 0 and c.status not in excluded][:6]
    unresolved = tuple(c for rank, c in ranked if rank > 0 and c.status in {'conflicting', 'unresolved'})
    entities = {value for c in seeds for value in (
        c.statement.subject, '' if c.statement.object_is_literal else c.statement.object,
    ) if value}
    expanded = list(seeds)
    for claim in effective:
        if claim.status in excluded or claim in expanded:
            continue
        connected = claim.statement.subject in entities or (
            not claim.statement.object_is_literal and claim.statement.object in entities)
        if connected and len(expanded) < 12:
            expanded.append(claim)
    mapped_anchors = {c.evidence.anchor for c in raw}
    candidates = [(1.0, entry) for entry in store.text_search(tenant, terms)] + list(vectors)
    passages_by_anchor = {}
    for similarity, entry in candidates:
        if (not entry.mapped and entry.anchor not in mapped_anchors
                and (terms & _tokens(entry.text) or similarity >= .65)):
            passages_by_anchor.setdefault(entry.anchor, entry)
    passages = tuple(passages_by_anchor.values())[:5]
    return SearchResult(tuple(expanded), passages, unresolved, warning)
