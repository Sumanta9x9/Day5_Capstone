"""Tiny OpenRouter/OpenAI-compatible stub used to exercise the SRE rate-limit path with a REAL HTTP 429.

    stub = LLMStub(); stub.start(); settings.llm_base_url = stub.url
    stub.limit_models = {"anthropic/claude-sonnet-5.5"}   # these models now answer HTTP 429
    stub.stop()
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class LLMStub:
    def __init__(self) -> None:
        self.limit_models: set[str] = set()
        self.requests: list[str] = []
        self.answer = "Stub answer. [Source: stub | stub]"
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silence
                pass

            def do_POST(self):
                n = int(self.headers.get("content-length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                model = body.get("model", "")
                outer.requests.append(model)
                if model in outer.limit_models:
                    out, code = {"error": {"message": "429 Too Many Requests: rate limit exceeded", "code": 429}}, 429
                else:
                    out, code = {"id": "stub", "object": "chat.completion", "model": model, "choices": [
                        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": outer.answer}}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}, 200
                data = json.dumps(out).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                if code == 429:
                    self.send_header("retry-after", "1")
                self.end_headers()
                self.wfile.write(data)

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}/v1"

    def start(self) -> None:
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self._srv.shutdown()
