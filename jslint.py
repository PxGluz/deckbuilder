#!/usr/bin/env python3
"""
Catch unterminated JS string literals in the inline <script> blocks.

A real newline inside a '...' or "..." literal is a SyntaxError that kills the
entire script -- which silently blanked the UI twice during development, with
no server-side symptom at all.

This walks the source as a small state machine rather than counting quotes:

  * a quote inside another string (class="x" within a '...' literal) is data
  * template literals legitimately span lines
  * a backtick inside a ${...} expression opens a NEW template, it does not
    close the outer one -- getting that wrong makes a later "/" look like the
    start of a regex
  * regex literals are recognised from the preceding token, so /[&<>"]/ is not
    mistaken for a string

    python jslint.py                       # all three UI modules
    python jslint.py deckbuilder.py
"""
import re
import sys

DEFAULT = ["deckbuilder.py", "maker_ui.py", "viewer_ui.py", "tabletop_ui.py"]

NL = chr(10)
BACKSLASH = chr(92)

# after one of these, a '/' begins a regex literal rather than a division
REGEX_OK = set("(,=:[!&|?{};+-*%~^<>" + NL)


def scan(js):
    """Return [(line, message)] for every unterminated literal."""
    errors = []
    i, n, line = 0, len(js), 1
    stack = [["code", 0]]          # frames: ["code", brace_depth] | ["tmpl"]
    in_s = in_d = in_re = False
    line_comment = block_comment = False
    prev_sig = NL

    while i < n:
        ch = js[i]
        nxt = js[i + 1] if i + 1 < n else ""

        if ch == NL:
            if in_s or in_d:
                errors.append((line, "unterminated string literal"))
                in_s = in_d = False        # recover: report each one once
            if in_re:
                errors.append((line, "unterminated regex literal"))
                in_re = False
            line_comment = False
            line += 1
            i += 1
            continue

        if line_comment:
            i += 1
            continue
        if block_comment:
            if ch == "*" and nxt == "/":
                block_comment = False
                i += 2
            else:
                i += 1
            continue

        if in_s or in_d or in_re:
            if ch == BACKSLASH:
                i += 2
                continue
            if (in_s and ch == "'") or (in_d and ch == '"') or (in_re and ch == "/"):
                in_s = in_d = in_re = False
            i += 1
            continue

        top = stack[-1]
        if top[0] == "tmpl":               # inside a template literal
            if ch == BACKSLASH:
                i += 2
                continue
            if ch == "`":
                stack.pop()
            elif ch == "$" and nxt == "{":
                stack.append(["code", 0])  # ${...} is real code again
                i += 2
                continue
            i += 1
            continue

        if ch == "/" and nxt == "/":
            line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            block_comment = True
            i += 2
            continue
        if ch == "/" and prev_sig in REGEX_OK:
            in_re = True
        elif ch == "'":
            in_s = True
        elif ch == '"':
            in_d = True
        elif ch == "`":
            stack.append(["tmpl"])
        elif ch == "{":
            top[1] += 1
        elif ch == "}":
            if top[1] == 0 and len(stack) > 1:
                stack.pop()                # closes a ${...}
            else:
                top[1] -= 1

        if not ch.isspace():
            prev_sig = ch
        i += 1
    return errors


def check(path):
    src = open(path, encoding="utf-8").read()
    blocks = re.findall(r"<script>(.*?)</script>", src, re.S)
    if not blocks:
        print(f"--   {path}: no inline script")
        return True
    ok = True
    for bi, block in enumerate(blocks):
        bad = scan(block)
        if bad:
            ok = False
            print(f"FAIL {path} block {bi}: {len(bad)} problem(s)")
            for ln, msg in bad[:8]:
                text = block.split(NL)[ln - 1].strip()[:70]
                print(f"       line {ln}: {msg}  ->  {text}")
        else:
            print(f"ok   {path} block {bi}: {len(block.splitlines())} lines clean")
    return ok


if __name__ == "__main__":
    sys.exit(0 if all(check(p) for p in (sys.argv[1:] or DEFAULT)) else 1)
