#!/usr/bin/env python3
"""Snapshot Lean 4's InfoView for MIL (Python 3.9+, standard library).

Run python3 extractor.py --root /path/to/mathematics_in_lean --out states.json
after lake exe cache get. Optionally list specific MIL/*.lean paths after flags.
Coordinates are 1-based source lines, inclusive. JSON keys are relative to --root.
A missing goal is different from an empty goal list. For a hole the goal is the
one immediately BEFORE sorry, not the misleading "no goals" after admitting it.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
from urllib.parse import unquote

GOAL = "$/lean/plainGoal"
TERM = "$/lean/plainTermGoal"
DONE = "Нет целей"
TOKEN = re.compile(r"(?<![\w'.])(by|sorry)(?![\w'])")


def code_lines(text):
    """Mask nested comments and string contents without shifting character offsets."""
    depth = 0
    quote = False
    for line in text.split("\n"):
        chars = list(line)
        i = 0
        while i < len(line):
            pair = line[i:i+2]
            if depth:
                if pair in ("/-", "-/"):
                    depth += 1 if pair == "/-" else -1
                    chars[i:i+2] = "  "
                    i += 2
                    continue
                chars[i] = " "
            elif quote:
                if line[i] == "\\" and i+1 < len(line):
                    chars[i:i+2] = "xx"
                    i += 2
                    continue
                quote = line[i] != '"'
                chars[i] = "x"
            elif pair == "--":
                del chars[i:]
                break
            elif pair == "/-":
                depth = 1
                chars[i:i+2] = "  "
                i += 2
                continue
            elif line[i] == '"':
                quote = True
                chars[i] = "x"
            i += 1
        yield line, "".join(chars).rstrip()



HOVER = "textDocument/hover"
# Dotted constants, accented variable names, Greek and subscript digits.
ID = re.compile(r"[^\W\d][\w'?!]*(?:\.[^\W\d][\w'?!]*)*")
SKIP = set("""import public open section namespace end private noncomputable module
variable variables universe universes def abbrev lemma theorem example class
structure inductive instance extends where deriving protected scoped attribute
infix infixl infixr notation local macro syntax nonrec mutual partial alias
set_option by sorry admit Type Sort Prop fun let have show if then else from with
match do return for in as at is of and true false calc case next suffices
rw erw simp simp_all only dsimp apply exact refine intro intros rintro obtain
cases rcases induction rename_i repeat first constructor assumption trivial rfl
ext congr use ring linarith nlinarith norm_num change unfold all_goals any_goals
by_cases by_contra try done check eval print reduce synth _""".split())
OMIT = re.compile(r"^(?:(?:public|private|meta)\s+)?(?:import|module|open|namespace|section|end|set_option|attribute)\b")


def extra_positions(rows, goals, holes, ask):
    """At most one term and two distinct identifier queries per source line."""
    selected = {}
    for n, (line, code) in enumerate(rows, 1):
        if not code.strip() or OMIT.match(code.lstrip()):
            continue
        ids = {}
        for m in ID.finditer(code):
            if m[0] not in SKIP and line[m.start():m.end()] == m[0]:
                ids.setdefault(m[0], m.start())
        rhs = code.rfind(":=")
        if str(n) not in goals and n not in holes and not code.lstrip().startswith("#"):
            # Prefer the start of the actual RHS. Avoid attributing a type
            # from an enclosing command to an unrelated line.
            k = rhs + 2 if rhs >= 0 else 0
            k += len(code[k:]) - len(code[k:].lstrip())
            if k == len(code) or (rhs < 0 and not line[k:k+1] in "⟨({[∀∃λ"):
                k = next(iter(ids.values()), None)
            if k is not None:
                match = ID.match(code, k)
                token = line[k:match.end()] if match else line[k]
                selected[ask(n, k, TERM)] = token
        # The declaration / first identifier and the first identifier on its RHS.
        entries = list(ids.items())
        if len(entries) > 2 and rhs != -1:
            entries[1] = next((e for e in entries[1:] if e[1] > rhs), entries[1])
        for token, k in entries[:2]:
            selected[ask(n, k, HOVER)] = token
    return selected


def extras(selected, replies):
    terms, hover = {}, {}
    for tag, token in selected.items():
        n, col, method = tag
        reply = replies.get(tag)
        if not isinstance(reply, dict):
            continue
        try:
            r = reply["range"]
            start, end = r["start"], r["end"]
            if not ((start["line"], start["character"]) <= (n-1, col)
                    < (end["line"], end["character"])):
                continue
            if method == TERM:
                if isinstance(reply.get("goal"), str) and reply["goal"].strip():
                    terms[str(n)] = dict(token=token, goal=reply["goal"], range=r)
            else:
                # Info.fmtHover? puts the signature FIRST. Later fences
                # may be docstring examples rather than the type.
                contents = reply["contents"]["value"].lstrip()
                m = re.match(r"```lean(?:4)?\s*\n(.*?)\n```", contents, re.S)
                if not m or not re.search(r":(?![=])", m[1]):
                    continue
                sig = m[1].strip()
                if sig.startswith(("example ", "#", "--", "/-")):
                    continue
                bucket = hover.setdefault(str(n), [])
                if not any(x["type"] == sig for x in bucket):
                    bucket.append(dict(token=token, type=sig, range=r))
        except (KeyError, TypeError, AttributeError):
            continue
    return terms, hover


def read_messages(stream, inbox):
    try:
        while True:
            size = None
            while True:
                line = stream.readline()
                if not line:
                    raise EOFError("Lean language server closed stdout")
                if not line.strip():
                    break
                key, _, value = line.partition(b":")
                if key.lower() == b"content-length":
                    size = int(value)
                elif not key.lower().startswith(b"content-"):
                    # Lake may print progress to stdout before exec.
                    print(line.decode(errors="replace").strip(), file=sys.stderr)
            if size is None:
                continue
            body = stream.read(size)
            if len(body) != size:
                raise EOFError("Truncated LSP body")
            inbox.put(json.loads(body))
    except Exception as exc:
        inbox.put(exc)


class Lean:
    def __init__(self, root, timeout, batch):
        self.queue = queue.Queue()
        self.timeout, self.batch = timeout, batch
        self.root = root
        self.seq = 0
        self.disabled = set()
        self.uri = None
        self.diags = []
        self.proc = subprocess.Popen(
            ["lake", "env", "lean", "--server"], cwd=root,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )
        threading.Thread(target=read_messages, args=(self.proc.stdout, self.queue),
                         daemon=True).start()

    def initialize(self):
        uri = self.root.as_uri()
        self.request("initialize", {
            "processId": os.getpid(), "rootUri": uri,
            "workspaceFolders": [{"uri": uri, "name": self.root.name}],
            "capabilities": {"lean": {"incrementalDiagnosticSupport": True,
                                       "silentDiagnosticSupport": True}},
        })
        self.notify("initialized", {})

    def send(self, **payload):
        data = json.dumps(dict(jsonrpc="2.0", **payload), ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8")
        self.proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        self.proc.stdin.flush()

    def notify(self, method, params):
        self.send(method=method, params=params)

    def handle(self, msg):
        method = msg["method"]
        p = msg.get("params") or {}
        if "id" in msg:
            # LSP server-initiated requests, including registration and refresh.
            result = None
            if method == "workspace/configuration":
                result = [None] * len(p["items"])
            elif method == "workspace/workspaceFolders":
                result = [{"uri": self.root.as_uri(), "name": self.root.name}]
            self.send(id=msg["id"], result=result)
        elif method == "textDocument/publishDiagnostics":
            if unquote(p["uri"]) == self.uri and p.get("version") in (None, 1):
                if not p.get("isIncremental", False):
                    self.diags.clear()
                self.diags.extend(p["diagnostics"])
        elif method in ("window/showMessage", "window/logMessage") and p.get("type") == 1:
            print("Lean:", p.get("message", ""), file=sys.stderr)

    def many(self, requests, timeout=None):
        """Bounded pipelining, with independent response IDs. No sleeps or polling."""
        requests = iter(requests)
        pending = {}
        seconds = timeout or self.timeout
        deadline = time.monotonic() + seconds
        while True:
            while len(pending) < self.batch:
                item = next(requests, None)
                if item is None:
                    break
                tag, method, params = item
                if method in self.disabled:
                    yield tag, None
                    continue
                self.seq += 1
                pending[self.seq] = (tag, method)
                self.send(id=self.seq, method=method, params=params)
            if not pending:
                break
            try:
                msg = self.queue.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise TimeoutError(f"No response after {seconds}s: {list(pending.values())[:3]}") from None
            if isinstance(msg, Exception):
                raise msg
            if "method" in msg:
                self.handle(msg)
                continue
            if msg.get("id") not in pending:
                continue
            tag, method = pending.pop(msg["id"])
            if "error" in msg and method in (TERM, HOVER):
                if msg["error"].get("code") == -32601:
                    self.disabled.add(method)
                yield tag, None
                continue
            if "error" in msg:
                raise RuntimeError(f"{method} {tag}: {msg['error']}")
            deadline = time.monotonic() + seconds
            yield tag, msg["result"]

    def request(self, method, params, timeout=None):
        return dict(self.many([(0, method, params)], timeout))[0]

    def close(self):
        if self.proc.poll() is None:
            try:
                self.request("shutdown", {}, timeout=5)
                self.notify("exit", {})
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
        self.proc.stdin.close()
        self.proc.stdout.close()

    def extract(self, path, no_build=False):
        uri = path.as_uri()
        self.uri = unquote(uri)
        self.diags.clear()
        raw_text = path.read_bytes()
        text = raw_text.decode("utf-8").replace("\r\n", "\n")
        self.notify("textDocument/didOpen", {
            "textDocument": {"uri": uri, "languageId": "lean4", "version": 1, "text": text},
            "dependencyBuildMode": "never" if no_build else "always",
        })
        try:
            self.request("textDocument/waitForDiagnostics", {"uri": uri, "version": 1})
            rows = list(code_lines(text))
            queries = {}
            holes = {}
            bys = {}
            extra_holes = {}
            def ask(n, offset, method=GOAL):
                col = len(rows[n-1][0][:offset].encode("utf-16-le")) // 2
                tag = (n, col, method)
                queries[tag] = (tag, method, {"textDocument": {"uri": uri},
                                  "position": {"line": n-1, "character": col}})
                return tag

            positions = {}
            for n, (raw, code) in enumerate(rows, 1):
                if not code.strip():
                    continue
                first = len(code) - len(code.lstrip())
                tokens = list(TOKEN.finditer(code))
                by = next((t for t in tokens if t[0] == "by"), None)
                sorry = next((t for t in tokens if t[0] == "sorry"), None)
                if by:
                    bys[n] = ask(n, by.end())
                if sorry:
                    holes[n] = (ask(n, sorry.start()), ask(n, sorry.start()+1, TERM))
                    extra_holes[n] = [ask(n, t.start()+1, TERM) for t in tokens
                                      if t[0] == "sorry" and t.start() != sorry.start()]
                # Positions are queried exactly, including nested tactics and blocks.
                positions[n] = (ask(n, first), ask(n, len(code)))

            results = dict(self.many(queries.values()))
            def goal(key):
                result = results.get(key)
                if result is None:
                    return None
                return "\n\n".join(result["goals"]) or DONE

            before = {}
            goals = {}
            for n, (first, last) in positions.items():
                pre = goal(first)
                if pre is None:
                    pre = goal(bys.get(n))
                post = goal(last)
                if n in holes:
                    key, termkey = holes[n]
                    pre_hole = goal(key)
                    term = results[termkey]
                    # 'sorry' may be a proof term inside a tactic such as 'have'.
                    if term and term["range"]["start"] == queries[key][2]["position"]:
                        post = term["goal"]
                    elif pre_hole and pre_hole != DONE:
                        post = pre_hole
                    elif term:
                        post = term["goal"]
                    elif pre and pre != DONE:
                        post = pre
                    else:
                        post = None
                    if extra_holes[n]:
                        # Multiple term holes on one line (Subset.antisymm in §4.1).
                        further = [results[t]["goal"] for t in extra_holes[n] if results[t]]
                        if post and len(further) == len(extra_holes[n]):
                            post = "\n\n".join(f"sorry {i}\n{g}" for i, g in
                                               enumerate([post, *further], 1))
                        else:
                            raise ValueError(f"Unresolved term holes in {path} line {n}")
                if pre is not None:
                    before[str(n)] = pre
                if post is not None:
                    goals[str(n)] = post

            selected = extra_positions(rows, goals, holes, ask)
            replies = {}
            try:
                replies.update(self.many((queries[k] for k in selected), timeout=min(20, self.timeout)))
            except TimeoutError as e:
                print(f"Skipping remaining optional queries: {e}", file=sys.stderr)
            terms, hover = extras(selected, replies)

            messages = []
            for d in self.diags:
                r = d["range"]
                start, end = r["start"], r["end"]
                line = 1 + start["line"]
                final = max(line, end["line"] + int(end["character"] > 0))
                messages.append({"line": line, "end": final, "severity": d.get("severity", 3),
                                 "text": d["message"]})
            messages.sort(key=lambda d: d["line"])
            return {"goals": goals, "before": before, "holes": sorted(holes), "messages": messages,
                    "terms": terms, "hover": hover, "sha256": hashlib.sha256(raw_text).hexdigest()}
        finally:
            self.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
            self.uri = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--out", type=Path, default=Path("states.json"))
    parser.add_argument("--timeout", type=int, default=600, help="seconds without an LSP reply")
    parser.add_argument("--batch", type=int, default=16, help="max in-flight requests")
    parser.add_argument("--no-build", action="store_true", help="dependencies already built")
    parser.add_argument("--strict", action="store_true", help="fail after saving if Lean emits errors")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.batch < 1 or args.timeout < 1:
        parser.error("timeout and batch must be positive")
    paths = ([(root / f).resolve() for f in args.files] if args.files
             else sorted(root.glob("MIL/C*/S*.lean")))
    if not paths or not all(p.is_file() for p in paths):
        parser.error(f"Missing Lean source files under {root}")
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    failed = []
    lean = Lean(root, args.timeout, args.batch)
    try:
        lean.initialize()
        for idx, path in enumerate(paths, 1):
            key = path.relative_to(root).as_posix()
            print(f"[{idx}/{len(paths)}] {key}", file=sys.stderr, flush=True)
            result = lean.extract(path, args.no_build)
            data[key] = result
            errors = [d for d in result["messages"] if d["severity"] == 1]
            missing = [n for n in result["holes"] if str(n) not in result["goals"]]
            print(f"  {len(result['goals'])} states, {len(result['messages'])} messages,"
                  f" {len(errors)} errors, unresolved holes {missing}", file=sys.stderr, flush=True)
            if errors:
                print(errors[0]["text"][:500], file=sys.stderr)
            if errors or missing:
                failed.append(key)
            tmp = out.with_name(out.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                           encoding="utf-8")
            tmp.replace(out)
    finally:
        lean.close()
    if failed and args.strict:
        sys.exit(f"Errors or missing states in {failed}")
    if not any(d["goals"] or d["messages"] or d["terms"] or d["hover"] for d in data.values()):
        sys.exit("No goals or diagnostics returned. Check the Lean toolchain and imports.")


if __name__ == "__main__":
    main()
