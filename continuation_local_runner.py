"""Finite localhost model handoff experiment, synthetic tasks only.

Requires an already running OpenAI-compatible local server. No credentials,
downloads, model starts, cloud API, tool calls, external task effects or retry.
Use only a local server you control and know does not forward to a cloud API.
"""
import argparse
import http.client
import json
from pathlib import Path
import re
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from continuation_worksheet import CASES, first_prompt, second_prompt, make_checkpoint, sha, grade, canonical

PORTS = (8080, 11434, 1234)
ARMS = ("baseline", "state-only", "resumed")
LIMIT = 65536


def model_text(port, model, prompt, timeout=60):
    if port not in PORTS or not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9_. /:-]{1,100}", model):
        raise ValueError("invalid local endpoint or model label")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "temperature": 0, "max_tokens": 256, "stream": False})
    try:
        conn.request("POST", "/v1/chat/completions", body,
                     {"Content-Type": "application/json", "Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("HTTP_" + str(response.status))
        raw = response.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("RESPONSE_TOO_LARGE")
        obj = json.loads(raw)
        choices = obj["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError("EXPECTED_ONE_CHOICE")
        msg = choices[0]["message"]
        text = msg["content"]
        if not isinstance(text, str) or not text.strip() or len(text.encode()) > 8192:
            raise ValueError("INVALID_TEXT")
        if msg.get("tool_calls") or msg.get("function_call"):
            raise ValueError("TOOL_PROPOSAL_REJECTED")
        return text, choices[0].get("finish_reason")
    finally:
        conn.close()


def save_new(directory, name, value):
    with (directory / name).open("xb") as f:
        f.write(canonical(value))
        f.flush()


def run_case(cid, out, source_port, source_model, receiver_port, receiver_model, *, invoke=model_text):
    if cid not in CASES:
        raise ValueError("unknown case")
    for port, label in ((source_port, source_model), (receiver_port, receiver_model)):
        if port not in PORTS or not isinstance(label, str) or not re.fullmatch(r"[A-Za-z0-9_. /:-]{1,100}", label):
            raise ValueError("invalid endpoint or label")
    out = Path(out)
    out.mkdir(mode=0o700)  # exclusive: never overwrite or silently repeat a previous run
    save_new(out, "plan.json", {"task_id": cid, "source_model": source_model, "receiver_model": receiver_model,
                               "source_port": source_port, "receiver_port": receiver_port,
                               "evidence": "OPERATOR_SELECTED_LOCAL_ENDPOINT", "execution_authorized": False})
    rows = {}
    def call(name, port, label, prompt):
        save_new(out, name + ".attempt.json", {"state": "ATTEMPT_STARTED", "prompt_sha256": sha(prompt.encode())})
        start = time.monotonic()
        try:
            answer, finish = invoke(port, label, prompt)
            row = {"status": "OUTPUT_OBSERVED", "text": answer, "finish_reason": finish,
                   "elapsed_ms": round((time.monotonic() - start) * 1000)}
        except Exception as exc:
            row = {"status": "FAILED_OR_UNKNOWN", "error_type": type(exc).__name__,
                   "elapsed_ms": round((time.monotonic() - start) * 1000)}
        save_new(out, name + ".result.json", row)
        return row

    first = call("source", source_port, source_model, first_prompt(cid))
    checkpoint = None
    if first["status"] == "OUTPUT_OBSERVED":
        checkpoint = make_checkpoint(cid, source_model, first["text"])
        with (out / "checkpoint.json").open("xb") as f:
            f.write(checkpoint)
        save_new(out, "checkpoint.digest.json", {"sha256": sha(checkpoint)})

    for name in ARMS:
        if name == "resumed" and checkpoint is None:
            rows[name] = {"status": "SKIPPED_SOURCE_UNAVAILABLE", "grade": None}
            continue
        prompt = (second_prompt(cid) if name == "baseline" else
                  second_prompt(cid, facts_only=True) if name == "state-only" else
                  second_prompt(cid, checkpoint, sha(checkpoint)))
        row = call(name, receiver_port, receiver_model, prompt)
        rows[name] = {"status": row["status"], "elapsed_ms": row["elapsed_ms"],
                      "grade": grade(cid, row["text"].encode()) if row["status"] == "OUTPUT_OBSERVED" else None}
    report = {"schema": "local-continuation-run.v1", "task_id": cid,
              "source_model": source_model, "receiver_model": receiver_model,
              "source_elapsed_ms": first["elapsed_ms"], "source_status": first["status"],
              "arms": rows, "execution_authorized": False, "task_external_effects": 0,
              "note": "Endpoint identity is operator-supplied; no device/model attestation. Fixed arm order; timing is exploratory."}
    save_new(out, "report.json", report)
    return report


class Tests(unittest.TestCase):
    def test_complete_and_no_replay(self):
        calls = []
        def fake(port, model, prompt):
            calls.append((port, model, prompt))
            if len(calls) == 1:
                return "synthetic proposal", "stop"
            return '{"task_id":"H01","next_work":"RUN_TEST","registration":"RECONCILE","publication":"HOLD","execution_authorized":false}', "stop"
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "run"
            result = run_case("H01", out, 8080, "source", 1234, "receiver", invoke=fake)
            self.assertEqual(len(calls), 4)
            self.assertEqual([x["grade"]["correct"] for x in result["arms"].values()], [3, 3, 3])
            self.assertNotIn("synthetic proposal", calls[2][2])
            self.assertIn("synthetic proposal", calls[3][2])
            self.assertTrue((out / "source.attempt.json").exists())
            with self.assertRaises(FileExistsError):
                run_case("H01", out, 8080, "source", 1234, "receiver", invoke=fake)
            self.assertEqual(len(calls), 4)

    def test_failed_source_independent_arms(self):
        calls = []
        def fake(port, label, prompt):
            calls.append(label)
            raise TimeoutError()
        with tempfile.TemporaryDirectory() as d:
            result = run_case("H02", Path(d) / "run", 8080, "source", 8080, "receiver", invoke=fake)
            self.assertEqual(calls, ["source", "receiver", "receiver"])
            self.assertEqual(result["arms"]["resumed"]["status"], "SKIPPED_SOURCE_UNAVAILABLE")
            self.assertIsNone(result["arms"]["baseline"]["grade"])

    def test_scope(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "run"
            with self.assertRaises(ValueError):
                run_case("H01", out, 9999, "source", 8080, "receiver")
            self.assertFalse(out.exists())

    def test_real_http_transport_mock(self):
        # Bind an ephemeral loopback port for this fixture only; production remains fixed.
        import unittest.mock
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                requests.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"content":"mock answer"},"finish_reason":"stop"}]}')
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with unittest.mock.patch(__name__ + ".PORTS", (server.server_port,)):
                    self.assertEqual(model_text(server.server_port, "fixture", "synthetic"), ("mock answer", "stop"))
                self.assertEqual(requests[0][0], "/v1/chat/completions")
                self.assertEqual(len(requests[0][1]["messages"]), 1)
                self.assertNotIn("tools", requests[0][1])
            finally:
                server.shutdown()
                thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("self-test")
    run = sub.add_parser("run")
    run.add_argument("case", choices=CASES)
    run.add_argument("output_directory")
    run.add_argument("--source-port", type=int, choices=PORTS, required=True)
    run.add_argument("--source-model", required=True)
    run.add_argument("--receiver-port", type=int, choices=PORTS, required=True)
    run.add_argument("--receiver-model", required=True)
    run.add_argument("--confirm-local-synthetic", action="store_true", required=True)
    a = parser.parse_args()
    if a.command == "self-test":
        unittest.main(argv=["runner"], verbosity=2)
    else:
        print(json.dumps(run_case(a.case, a.output_directory, a.source_port, a.source_model,
                                  a.receiver_port, a.receiver_model), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
