"""Decode the answer field of an ordered JSON response as it arrives."""
import json
import re


PREFIX = re.compile(
    r'^\s*\{\s*"status"\s*:\s*"answered"\s*,\s*"source_ids"\s*:\s*(\[[^\]]*\])'
    r'\s*,\s*"answer"\s*:\s*"', re.DOTALL
)


def partial_string(value: str) -> str:
    """Decode complete JSON string characters, leaving incomplete escapes buffered."""
    i = 0
    while i < len(value):
        if value[i] == '"':
            break
        if value[i] == "\\":
            if i + 1 >= len(value):
                break
            if value[i + 1] == "u":
                if i + 6 > len(value):
                    break
                try:
                    code = int(value[i + 2:i + 6], 16)
                except ValueError:
                    break
                if 0xD800 <= code <= 0xDBFF:
                    if i + 12 > len(value) or value[i + 6:i + 8] != "\\u":
                        break
                    try:
                        low = int(value[i + 8:i + 12], 16)
                    except ValueError:
                        break
                    if not 0xDC00 <= low <= 0xDFFF:
                        break
                    i += 12
                else:
                    i += 6
            else:
                i += 2
        else:
            i += 1
    try:
        return json.loads('"' + value[:i] + '"')
    except ValueError:
        return ""


class AnswerStreamDecoder:
    def __init__(self, source_ids: set[str]):
        self.source_ids = source_ids
        self.buffer = ""
        self.emitted = ""

    def feed(self, delta: str) -> str:
        self.buffer += delta
        match = PREFIX.match(self.buffer)
        if not match:
            return ""
        try:
            ids = json.loads(match.group(1))
            if not ids or not all(isinstance(i, str) and i in self.source_ids for i in ids):
                return ""
        except ValueError:
            return ""
        decoded = partial_string(self.buffer[match.end():])
        if not decoded.startswith(self.emitted):
            return ""
        new = decoded[len(self.emitted):]
        self.emitted = decoded
        return new
