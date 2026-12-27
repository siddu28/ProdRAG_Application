from contextvars import ContextVar
import os
import logfire


def configure(service):
    token = os.getenv("LOGFIRE_TOKEN")
    logfire.configure(token=token, send_to_logfire=bool(token), service_name=service,
                      inspect_arguments=False, console=False)


usage = ContextVar("usage", default=None)


def invoke(model, prompt, stage):
    with logfire.span("Model completion", stage=stage) as span:
        result = model.invoke(prompt)
        span.set_attribute("gen_ai.response.model", result.response_metadata.get("model_name", "unknown"))
        counts = result.usage_metadata or {}
        total = counts.get("total_tokens", 0)
        span.set_attribute("gen_ai.usage.input_tokens", counts.get("input_tokens", 0))
        span.set_attribute("gen_ai.usage.output_tokens", counts.get("output_tokens", 0))
        stats = usage.get()
        if stats is not None:
            stats["calls"] += 1
            stats["tokens"] += total
        return result.content
