import re

XML_UNSAFE = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def xml_text(text: str) -> str:
    """Keep text that can be serialized to Word's XML."""
    return XML_UNSAFE.sub("\ufffd", text)
