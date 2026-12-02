"""Bounded verbatim evidence from an already permitted recording snapshot.

This module does not choose a sharing scope, call a model, or search outside the
records supplied by its authenticated caller.
"""
from __future__ import annotations

import math
import re
import urllib.parse


def _terms(value):
    return re.findall(r"[^\W_]+", value.casefold(), re.UNICODE)


def recording_url(base_url, recording_id, start=0, handoff_id=None):
    url = urllib.parse.urlsplit(base_url)
    if (not url.hostname or url.username or url.password or url.path not in ('', '/')
            or url.query or url.fragment or (
                url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in ('localhost', '127.0.0.1'))
            )):
        raise ValueError('Choose an HTTPS or local notebook URL')
    if not isinstance(recording_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', recording_id):
        raise ValueError('Invalid recording identity')
    if start is not None and (isinstance(start, bool) or not isinstance(start, (float, int)) or not math.isfinite(start) or start < 0):
        raise ValueError('Invalid source time')
    fragment = {'recording': recording_id}
    if start is not None:fragment['at'] = f'{start:g}'
    if handoff_id is not None:
        fragment['handoff'] = handoff_id
    return base_url.rstrip('/') + '/freebee/#' + urllib.parse.urlencode(fragment)


def find_quotes(records, query, *, limit=12, max_characters=12000, base_url='http://127.0.0.1:8740'):
    """Return full permitted line text with source ranges, never invented citations."""
    if not isinstance(query, str) or len(query) > 512:
        raise ValueError('Use a query of at most 512 characters')
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError('Invalid result limit')
    if isinstance(max_characters, bool) or not isinstance(max_characters, int) or not 1 <= max_characters <= 16000:
        raise ValueError('Invalid evidence budget')
    terms = list(dict.fromkeys(_terms(query)))[:20]
    if not terms:
        return {'quotes': [], 'query': query, 'characters': 0, 'omitted_matches': 0, 'method': 'verbatim'}
    matches = []
    seen = set(); scanned = 0; scanned_characters = 0; partial = False
    for record in records:
        identity = record.get('id')
        revision = record.get('revision')
        if not identity or not isinstance(revision, str):
            continue
        timed = (record.get('transcript') or {}).get('audio_timeline') == 'retained-framed-audio'
        for index, segment in enumerate((record.get('transcript') or {}).get('segments', [])):
            if scanned >= 5000 or scanned_characters >= 1000000:
                partial = True; break
            scanned += 1
            value = segment.get('text')
            if not isinstance(value, str):
                continue
            scanned_characters += len(value)
            words = _terms(value)
            hit = sum(any(word.startswith(term) for word in words) for term in terms)
            if not hit:
                continue
            start, end = segment.get('start'), segment.get('end')
            if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) for n in (start, end)) or not 0 <= start <= end:
                continue
            key = (identity, revision, start, end, value)
            if key in seen:
                continue
            seen.add(key)
            matches.append((hit, len(matches), {'recording_id': identity, 'revision': revision,
                'title': str(record.get('title') or 'Recording'), 'start': start if timed else None, 'end': end if timed else None,
                'timing_available': timed,
                'text': value, 'line_index_in_permitted_excerpt': index,
                'source_url': recording_url(base_url, identity, start if timed else None)}))
        if partial: break
    matches.sort(key=lambda item: (-item[0], item[1]))
    quotes = []; used = 0
    for _, _, quote in matches:
        if len(quotes) == limit:
            break
        size = len(quote['text'])
        # Whole reviewed lines only. A budget never causes a new, unreviewed excerpt.
        if used + size > max_characters:
            continue
        quotes.append(quote); used += size
    return {'quotes': quotes, 'query': query, 'characters': used,
            'omitted_matches': len(matches) - len(quotes), 'method': 'verbatim',
            'coverage': {'status': 'partial' if partial else 'complete', 'scanned_lines': scanned}}
