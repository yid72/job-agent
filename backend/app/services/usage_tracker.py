
from dataclasses import dataclass, field
from threading import Lock

# Prices in USD per 1M tokens — verify at https://www.anthropic.com/pricing
PRICING = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50},
    "claude-opus-4-8": {"input": 5.00, "output": 25.00},
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00},
    "claude-sonnet-4-5": {"input": 3.00, "output": 15.00},
    "claude-3-5-haiku-latest": {"input": 0.80, "output": 4.00},
}


@dataclass
class UsageTracker:
    input_tokens: dict[str, int] = field(default_factory=dict)
    output_tokens: dict[str, int] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock, repr=False)

    def record(self, model: str, input_tokens: int, output_tokens: int = 0) -> None:
        with self._lock:
            self.input_tokens[model] = self.input_tokens.get(model, 0) + input_tokens
            self.output_tokens[model] = self.output_tokens.get(model, 0) + output_tokens

    def summary(self) -> dict:
        models = {}
        total_cost = 0.0
        for model in set(self.input_tokens) | set(self.output_tokens):
            inp = self.input_tokens.get(model, 0)
            out = self.output_tokens.get(model, 0)
            prices = PRICING.get(model, {"input": 0.0, "output": 0.0})
            cost = (inp * prices["input"] + out * prices["output"]) / 1_000_000
            total_cost += cost
            models[model] = {
                "input_tokens": inp,
                "output_tokens": out,
                "cost_usd": round(cost, 6),
            }
        return {"models": models, "total_cost_usd": round(total_cost, 6)}