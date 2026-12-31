import html
import json
from pipeline.pricing import PricingParser, refresh
from pipeline.economics import load_prices


def test_standard_rates_and_overrides(tmp_path):
    props = {"tier": [0, "standard"], "rows": [1, [
        [1, [[0, "gpt-example"], [0, 8], [0, 0.4], [0, 10], [0, 40]]]
    ]]}
    parser = PricingParser()
    parser.feed('<astro-island props="' + html.escape(json.dumps(props), quote=True) + '"></astro-island>')
    assert parser.rates["gpt-example"] == {"input": 8, "cached": 0.4, "output": 40}
    cache = tmp_path / "experiments" / "pricing-openai.json"
    cache.parent.mkdir()
    cache.write_text(json.dumps({"fetched_at": 9999999999, "rates": parser.rates}))
    assert refresh(tmp_path)["rates"] == parser.rates
    (tmp_path / "routing-prices.json").write_text(json.dumps({"gpt-example": {"input": 1, "cached": 0, "output": 2}}))
    assert load_prices(tmp_path)["gpt-example"]["input"] == 1
    assert load_prices(tmp_path)["openai/gpt-example"]["input"] == 1


def test_provider_identity_prevents_cross_provider_rates(tmp_path):
    from pipeline.economics import summarize
    usage = {"input_tokens": 1000, "cached_input_tokens": 500, "output_tokens": 100}
    run = {"attempts": [{"worker": {"model": "model", "provider": "other", "usage": usage}}],
           "events": ["COMPLETED"]}
    assert summarize(run, {"openai/model": {"input": 1, "cached": 0.1, "output": 2}})["cost"] is None
    run["attempts"][0]["worker"]["provider"] = "openrouter"
    assert summarize(run, {"openrouter/model": {"input": 1, "cached": 0.1, "output": 2}})["cost"] is not None


def test_direct_provider_table_parsers():
    from pipeline.pricing import anthropic_rates, google_rates
    anthropic = "<tr><td>Claude Opus 5.6</td>" + "".join(
        f"<td>${v} / MTok</td>" for v in (4, 20, 5, 8, 0.2)) + "</tr>"
    assert anthropic_rates(anthropic)["claude-opus-5-6"] == {
        "input": 4, "output": 20, "cached": .2, "cache_write_5m": 5, "cache_write_1h": 8}
    tiered = anthropic.replace("Opus 5.6", "Haiku 5.5").replace("$4 / MTok", "$4 / MTok for prompts up to 100,000 tokens")
    assert anthropic_rates(tiered)["claude-haiku-5-5"]["max_prompt"] == 100_000
    rows = "".join(f"<tr><td>{name}</td><td>Free</td><td>${value}</td></tr>" for name, value in
                   [("Input price", 1), ("Output price (including thinking)", 5), ("Context caching price", .1)])
    page = "## Gemini Test {#test}\n\n*[`gemini-test`](/docs/models/gemini-test)*\nStandard\n<table>" + rows + "</table>"
    assert google_rates(page)["gemini-test"] == {"input": 1, "output": 5, "cached": .1}
    assert google_rates(page.replace("$0.1", "Not available")) == {}


def test_a_named_organization_uses_the_published_prices_but_not_another_ones_contract(tmp_path):
    own, shared = tmp_path / "own", tmp_path / "shared"

    def save(folder, at, rate):
        (folder / "experiments").mkdir(parents=True, exist_ok=True)
        (folder / "experiments" / "pricing-anthropic.json").write_text(json.dumps(
            {"fetched_at": at, "rates": {"claude-opus-5-6": {"input": rate, "cached": 1, "output": 1}}}))

    save(shared, 20, 4)
    (shared / "routing-prices.json").write_text(json.dumps({"private/model": {"input": 9, "cached": 9, "output": 9}}))
    own.mkdir()
    assert load_prices(own) == {}
    assert load_prices(own, shared) == {"anthropic/claude-opus-5-6": {"input": 4, "cached": 1, "output": 1}}
    (own / "routing-prices.json").write_text(json.dumps({"claude-opus-5-6": {"input": 2, "cached": 0, "output": 2}}))
    assert load_prices(own, shared)["anthropic/claude-opus-5-6"]["input"] == 2  # Also without the provider.
    listed = json.loads((shared / "experiments" / "pricing-anthropic.json").read_text())
    listed["rates"]["claude-opus-5-6"] |= {"cache_write_5m": 5, "cache_write_1h": 8, "max_prompt": 100}
    (shared / "experiments" / "pricing-anthropic.json").write_text(json.dumps(listed))
    assert load_prices(own, shared)["anthropic/claude-opus-5-6"] == {
        "input": 2, "cached": 0, "output": 2, "cache_write_5m": 5, "cache_write_1h": 8, "max_prompt": 100}
    (own / "routing-prices.json").unlink()
    save(own, 10, 3)  # An old copy does not hide the refreshed list, but keeps models that only it has.
    path = own / "experiments" / "pricing-anthropic.json"
    old = json.loads(path.read_text())
    old["rates"]["claude-old"] = {"input": 7, "cached": 7, "output": 7}
    path.write_text(json.dumps(old))
    assert load_prices(own, shared)["anthropic/claude-old"]["input"] == 7
    assert load_prices(own, shared)["anthropic/claude-opus-5-6"]["input"] == 4
    (own / "routing-prices.json").write_text(json.dumps({"anthropic/claude-opus-5-6": {"input": 2, "cached": 0, "output": 2}}))
    assert load_prices(own, shared)["anthropic/claude-opus-5-6"]["input"] == 2
