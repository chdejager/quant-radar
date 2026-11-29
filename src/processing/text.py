"""Text normalization for source-provided markup."""

from html.parser import HTMLParser


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def strip_markup(text):
    parser = TextParser()
    parser.feed(text)
    parser.close()
    return " ".join(" ".join(parser.parts).split())
