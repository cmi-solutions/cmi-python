"""CC5: CMI's XML API format and transport, shared by the kits that call it."""

from .transport import MAX_RESPONSE_BYTES, CC5Transport, HttpPost, HttpResponse, require_text, urllib_http_post
from .xml import CC5Node, CC5Response, CC5XmlError, build_cc5_request, escape_xml, parse_cc5_response

__all__ = [
    "MAX_RESPONSE_BYTES",
    "CC5Node",
    "CC5Response",
    "CC5Transport",
    "CC5XmlError",
    "HttpPost",
    "HttpResponse",
    "build_cc5_request",
    "escape_xml",
    "parse_cc5_response",
    "require_text",
    "urllib_http_post",
]
