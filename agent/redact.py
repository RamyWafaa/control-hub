"""Hide passwords, keys and tokens before a command line leaves this computer."""
import re

_NAMED = re.compile(r'(?i)([\w-]*(?:token|api[-_]?key|secret|password|passwd|credential)[\w-]*["\']?\s*[=: ]\s*)("[^"]*"|\'[^\']*\'|\S+)')
_URL_LOGIN = re.compile(r'(://)[^@\s/]+@')
_BEARER = re.compile(r'(?i)((?:bearer|basic)\s+)[^\s"\']+')
_URL_KEY = re.compile(r'(?i)([?&](?:key|sig|signature|auth|code)=)[^&\s"\']+')
_ENCODED = re.compile(r'(?i)(-e(?:nc|ncodedcommand)?\s+)[A-Za-z0-9+/=]{40,}')


def redact(text, limit=240):
    text = _BEARER.sub(r'\1***', text or '')
    text = _URL_KEY.sub(r'\1***', text)
    text = _NAMED.sub(r'\1***', text)
    text = _URL_LOGIN.sub(r'\1***@', text)
    text = _ENCODED.sub(r'\1(hidden)', text)
    return text if len(text) <= limit else text[:limit] + '...'
