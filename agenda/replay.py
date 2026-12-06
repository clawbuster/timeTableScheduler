"""Strict offline replay for the bundled examples at the model HTTP boundary."""
import hashlib
import json
from contextlib import asynccontextmanager

import httpx2
from agents import OpenAIChatCompletionsModel
from openai import AsyncOpenAI

from .calendars import ROOT
from .vision import images

EXAMPLES = ROOT / "examples"
SAMPLE_REQUEST = "Move soccer practice from Wednesday to Tuesday."


def fingerprint(url):
    return hashlib.sha256(url.encode("ascii")).digest()


class ReplayTransport:
    def __init__(self):
        expected = json.loads((EXAMPLES / "expected.json").read_text(encoding="utf-8"))
        self.pages = {}
        for name, groups in (("timetable.pdf", (expected[:3], expected[3:])),
                             ("timetable.png", (expected,))):
            for (_, url), rows in zip(images(EXAMPLES / name), groups, strict=True):
                self.pages[fingerprint(url)] = [
                    {**r, "week_rule": "all", "evidence": r["title"], "uncertainty": None,
                     "time_basis": "printed", "annotation": None} for r in rows]
        self.calls = 0

    def move_call(self, text):
        if text != SAMPLE_REQUEST:
            raise ValueError("The offline replay only supports its documented example request.")
        return "stage_move", dict(title_query="soccer practice", source_date="2026-12-09",
                                  target_date="2026-12-08", target_start=None, target_end=None)

    def __call__(self, request):
        body = json.loads(request.content)
        self.calls += 1
        tools = [t["function"]["name"] for t in body.get("tools", [])]
        if body.get("response_format", {}).get("type") == "json_schema":
            content = body["messages"][-1]["content"]
            url = next(v["image_url"]["url"] for v in content if v["type"] == "image_url")
            rows = self.pages[fingerprint(url)]
            msg = {"role": "assistant", "content": json.dumps({"rows": rows, "warnings": [], "first_date_iso": None})}
            reason = "stop"
        else:
            args = {}
            if "stage_move" in tools:
                name, args = self.move_call(body["messages"][-1]["content"])
            elif len(tools) == 1:
                name = tools[0]
            else:
                raise ValueError(f"Unexpected SDK tools in the example replay: {tools}")
            msg = {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"call_{self.calls}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}
            reason = "tool_calls"
        return httpx2.Response(200, json={
            "id": f"chatcmpl-replay{self.calls}", "object": "chat.completion", "created": 1,
            "model": "fixture-replay", "choices": [{"index": 0, "message": msg, "finish_reason": reason}],
        })


@asynccontextmanager
async def replay_model():
    transport = httpx2.MockTransport(ReplayTransport())
    async with AsyncOpenAI(api_key="offline-demo", base_url="https://replay.invalid/v1/",
                           http_client=httpx2.AsyncClient(transport=transport, trust_env=False), max_retries=0) as client:
        yield OpenAIChatCompletionsModel(model="fixture-replay", openai_client=client)
