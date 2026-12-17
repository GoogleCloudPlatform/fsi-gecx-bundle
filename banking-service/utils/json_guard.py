# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Non-throwing base64, UTF-8, and RFC-8259 JSON validation primitives."""

from __future__ import annotations

import base64
import json
import re

_BASE64_PATTERN: re.Pattern[str] = re.compile(
    r"^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$"
)
_JSON_NUM_PATTERN: re.Pattern[str] = re.compile(
    r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?"
)
_JSON_STR_PATTERN: re.Pattern[str] = re.compile(
    r'"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"'
)
_MAX_JSON_DEPTH: int = 64
_MAX_NUM_LEN: int = 1000
_WHITESPACE: str = " \t\r\n"


def _skip_ws(text: str, pos: int) -> int:
    length: int = len(text)
    while pos < length and text[pos] in _WHITESPACE:
        pos += 1
    return pos


def _scan_container(text: str, pos: int, depth: int, is_object: bool) -> int:
    close_ch: str = "}" if is_object else "]"
    pos = _skip_ws(text, pos + 1)
    if pos < len(text) and text[pos] == close_ch:
        return pos + 1
    while pos < len(text):
        if is_object:
            key_match: re.Match[str] | None = _JSON_STR_PATTERN.match(text, pos)
            if key_match is None:
                return -1
            pos = _skip_ws(text, key_match.end())
            if pos >= len(text) or text[pos] != ":":
                return -1
            pos += 1
        pos = _scan_json_value(text, pos, depth + 1)
        if pos < 0:
            return -1
        pos = _skip_ws(text, pos)
        if pos >= len(text):
            return -1
        if text[pos] == close_ch:
            return pos + 1
        if text[pos] != ",":
            return -1
        pos = _skip_ws(text, pos + 1)
    return -1


def _scan_json_value(text: str, pos: int, depth: int) -> int:
    pos = _skip_ws(text, pos)
    if pos >= len(text) or depth > _MAX_JSON_DEPTH:
        return -1
    ch: str = text[pos]
    if ch == '"':
        str_match: re.Match[str] | None = _JSON_STR_PATTERN.match(text, pos)
        return str_match.end() if str_match is not None else -1
    if ch == "{":
        return _scan_container(text, pos, depth, True)
    if ch == "[":
        return _scan_container(text, pos, depth, False)
    if ch in ("t", "f", "n"):
        for literal in ("true", "false", "null"):
            if text.startswith(literal, pos):
                return pos + len(literal)
        return -1
    if ch == "-" or ch.isdigit():
        num_match: re.Match[str] | None = _JSON_NUM_PATTERN.match(text, pos)
        if num_match is None or (num_match.end() - pos) > _MAX_NUM_LEN:
            return -1
        return num_match.end()
    return -1


def decode_pubsub_json_dict(raw_data: str) -> dict[str, object] | None:
    """Safely decode a base64-encoded JSON object without raising on malformed input."""
    if not raw_data:
        return {}
    if len(raw_data) % 4 != 0 or _BASE64_PATTERN.fullmatch(raw_data) is None:
        return None
    raw_bytes: bytes = base64.b64decode(raw_data)
    decoded_str: str = raw_bytes.decode("utf-8", errors="ignore")
    if decoded_str.encode("utf-8") != raw_bytes:
        return None
    end_pos: int = _scan_json_value(decoded_str, 0, 0)
    if end_pos < 0 or _skip_ws(decoded_str, end_pos) != len(decoded_str):
        return None
    parsed: object = json.loads(decoded_str)
    return parsed if isinstance(parsed, dict) else None
