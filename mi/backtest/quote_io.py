import json

from mi.backtest.delay import QuoteArchive


def load_quote_archive(raw: bytes, *, json_lines: bool) -> QuoteArchive:
    if not json_lines:
        return QuoteArchive.model_validate_json(raw)
    lines = raw.splitlines()
    if not lines:
        raise ValueError("Quote capture header is missing")
    try:
        header = json.loads(lines[0])
        if not isinstance(header, dict) or header.keys() != {"source", "taker"}:
            raise ValueError("Expected a quote capture source and taker")
        quotes = [json.loads(line) for line in lines[1:]]
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Invalid JSON line in quote capture") from None
    return QuoteArchive.model_validate_json(json.dumps({**header, "quotes": quotes}, allow_nan=False))
