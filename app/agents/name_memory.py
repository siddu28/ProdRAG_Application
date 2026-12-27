"""Explicit name statements and questions, scoped to the current conversation."""
import re

_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
_DECLARE = re.compile(
    r"(?:(?:hi|hey|hello)[,! ]+)?"
    rf"(?:(?:please )?remember (?:that )?)?(?:my name is |my name as |(?:please )?call me )"
    rf"(?P<name>{_WORD}(?: {_WORD}){{0,3}}?)"
    r"(?:[.!;, ]+(?:and )?(?:please )?remember (?:my name|me|it|that|this)(?: please)?)?[.!]*",
    re.I,
)
_RECALL = re.compile(
    r"(?:what(?: is| was|'s|’s) my name|do you (?:know|remember) my name|"
    r"(?:can you )?(?:tell me|recall) my name|what did i say my name (?:is|was))"
    r"(?: again)?[.?!]*",
    re.I,
)


def declared_name(text):
    match = _DECLARE.fullmatch(" ".join(text.split()))
    if match:
        name = match["name"]
        if not re.search(r"\b(and|but|not|please|remember|if|or)\b", name, re.I):
            return name.title() if name.islower() else name
    return None


def is_name_request(question):
    return bool(declared_name(question) or _RECALL.fullmatch(" ".join(question.split())))


def name_reply(messages, saved_name=None):
    """Return both the reply and the fact to checkpoint. Read older chats lazily."""
    name = declared_name(messages[-1]["content"])
    if name:
        return f"I’ll remember your name as {name} in this conversation.", name
    if saved_name:
        return f"Your name is {saved_name}.", saved_name
    for message in reversed(messages[:-1]):
        if message["role"] == "user":
            name = declared_name(message["content"])
            if name:
                return f"Your name is {name}.", name
    return "I don’t know your name yet in this conversation. What should I call you?", None
