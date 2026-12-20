from dataclasses import dataclass

@dataclass(frozen=True)
class DemoMessage:
    prompt: str = ""

def format_message(message):
    return message.prompt

def parse_message(text):
    return DemoMessage(prompt=text)
