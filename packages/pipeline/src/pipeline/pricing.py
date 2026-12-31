"""Fetch OpenAI's standard short-context API list prices, with a daily cache."""
import html
from html.parser import HTMLParser
import json
import math
import re
from pathlib import Path
import time
from urllib.request import Request, urlopen

URL = "https://developers.openai.com/api/docs/pricing"
OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
ANTHROPIC_URL = "https://platform.claude.com/docs/en/about-claude/pricing"
GOOGLE_URL = "https://ai.google.dev/gemini-api/docs/pricing"
MAX_AGE = 86400

class PricingParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rates = {}

    def handle_starttag(self, tag, attrs):
        if tag != "astro-island":
            return
        attrs = dict(attrs)
        try:
            props = json.loads(html.unescape(attrs.get("props", "")))
            if props.get("tier") != [0, "standard"]:
                return
            for wrapped in props["rows"][1]:
                row = [cell[1] for cell in wrapped[1]]
                if len(row) < 4 or not isinstance(row[0], str):
                    continue
                name, input_rate, cached = row[:3]
                output = row[-1]
                if not name.startswith("gpt-") or any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in (input_rate, cached, output)):
                    continue
                self.rates[name] = {"input": input_rate, "cached": cached, "output": output}
        except (ValueError, KeyError, IndexError, TypeError):
            return

def anthropic_rates(page):
    rates = {}
    for row in re.findall(r"<tr\b[^>]*>.*?</tr>", page, re.S | re.I):
        text = html.unescape(re.sub(r"<[^>]+>", " ", row))
        name = re.search(r"Claude\s+(Opus|Sonnet|Haiku|Fable|Mythos)\s+(\d+(?:\.\d+)?)", text, re.I)
        amounts = re.findall(r"\$([0-9]+(?:\.[0-9]+)?)\s*/\s*MTok", text)
        if name and len(amounts) == 5:
            slug = "claude-" + name.group(1).lower() + "-" + name.group(2).replace(".", "-")
            rates[slug] = dict(input=float(amounts[0]), output=float(amounts[1]), cached=float(amounts[4]),
                               cache_write_5m=float(amounts[2]), cache_write_1h=float(amounts[3]))
            # Longer prompts have higher prices, which are not collected.
            if limit := re.search(r"for prompts up to ([0-9,]+) tokens", text):
                rates[slug]["max_prompt"] = int(limit.group(1).replace(",", ""))
    return rates


def google_rates(page):
    rates = {}
    text = html.unescape(page)
    headings = list(re.finditer(r"## Gemini[^\n]*\{#[^}]+\}[^\n]*\n\s*\*\[\x60(gemini-[a-z0-9.-]+)\x60\]", text))
    for index, match in enumerate(headings):
        section = text[match.end():headings[index+1].start() if index+1 < len(headings) else len(text)]
        standard = section.partition("Standard")[2].partition("</table>")[0]
        cells = []
        for row in re.findall(r"<tr>\s*(.*?)\s*</tr>", standard, re.S):
            cols = [re.sub(r"<[^>]+>", " ", x).strip() for x in re.findall(r"<t[dh]>(.*?)</t[dh]>", row, re.S)]
            if len(cols) >= 3:
                cells.append(cols)
        values = []
        for label in ("Input price", "Output price", "Context caching price"):
            row = next((r for r in cells if label in r[0]), None)
            amounts = re.findall(r"\$([0-9]+(?:\.[0-9]+)?)", row[2]) if row else []
            values.append(float(amounts[0]) if amounts else None)
        if all(v is not None for v in values):
            rates[match.group(1)] = dict(input=values[0], output=values[1], cached=values[2])
    return rates


def refresh(root, force=False, provider="openai"):
    urls = {"openai": URL, "openrouter": OPENROUTER_URL, "anthropic": ANTHROPIC_URL, "google": GOOGLE_URL}
    if provider not in urls:
        raise ValueError("Unsupported pricing provider")
    url = urls[provider]
    path = root / "experiments" / ("pricing-" + provider + ".json")
    try:
        old = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        old = {}
    if not force and time.time() - old.get("fetched_at", 0) < MAX_AGE:
        return old
    try:
        request = Request(url, headers={"User-Agent": "RealityRode/1.0"})
        with urlopen(request, timeout=10) as response:
            page = response.read(3_000_000).decode("utf8")
        if provider == "openai":
            parser = PricingParser()
            parser.feed(page)
            rates = parser.rates
        elif provider == "anthropic":
            rates = anthropic_rates(page)
        elif provider == "google":
            rates = google_rates(page)
        else:
            rates = {}
            for model in json.loads(page)["data"]:
                p = model.get("pricing", {})
                try:
                    # Missing cache rates may vary by endpoint. Do not guess.
                    values = [float(p[k])*1e6 for k in ("prompt", "input_cache_read", "completion")]
                    if all(math.isfinite(v) and v >= 0 for v in values):
                        rates[model["id"]] = dict(zip(("input", "cached", "output"), values))
                except (KeyError, TypeError, ValueError):
                    continue
        if not rates:
            raise ValueError("No standard rates found")
        result = {"fetched_at": time.time(), "source": url, "rates": rates}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(result), encoding="utf8")
        tmp.replace(path)
        return result
    except (OSError, ValueError, UnicodeError, KeyError, TypeError):
        return old

if __name__ == "__main__":
    from .records_location import record_root
    from .session_hook import find_core_root
    data = record_root(find_core_root()) / "data"
    refresh(data)
    refresh(data, provider="openrouter")
    refresh(data, provider="anthropic")
    refresh(data, provider="google")
