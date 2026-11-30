import threading
from langchain_core.callbacks import BaseCallbackHandler


class TokenUsageTracker(BaseCallbackHandler):
    """Tracks total LLM calls, input/output tokens, and KV-cache hits."""

    def __init__(self):
        self._lock = threading.Lock()
        self.total_calls = 0
        self.input_tokens = 0
        self.cached_tokens = 0
        self.output_tokens = 0

    def on_llm_end(self, response, **kwargs):
        in_tok = out_tok = cached_tok = 0
        for gen_list in response.generations or []:
            for gen in gen_list:
                usage = getattr(getattr(gen, "message", None), "usage_metadata", None) or {}
                in_tok += int(usage.get("input_tokens") or 0)
                out_tok += int(usage.get("output_tokens") or 0)
                cached_tok += int((usage.get("input_token_details") or {}).get("cache_read") or 0)

        if in_tok == 0 and isinstance(response.llm_output, dict):
            usage = response.llm_output.get("token_usage") or {}
            in_tok = int(usage.get("prompt_tokens") or 0)
            out_tok = int(usage.get("completion_tokens") or 0)
            cached_tok = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)

        with self._lock:
            self.total_calls += 1
            self.input_tokens += in_tok
            self.cached_tokens += cached_tok
            self.output_tokens += out_tok

    def format_summary(self, elapsed_seconds: float) -> str:
        cache_pct = (self.cached_tokens / self.input_tokens * 100) if self.input_tokens else 0.0
        return (
            f"Pipeline Summary | Time: {elapsed_seconds:.2f}s | LLM Calls: {self.total_calls} | "
            f"Input: {self.input_tokens:,} | KV Cached: {self.cached_tokens:,} ({cache_pct:.1f}%) | "
            f"Output: {self.output_tokens:,}"
        )
