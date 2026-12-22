"""Tell Vietnamese and English questions apart without a model call."""
import re

# Letters that Vietnamese uses and other Latin-script languages do not.
LETTERS = re.compile(r"[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉĩịọỏốồổỗộớờởỡợụủũứừửữựỳỵỷỹ]")
# Function words only: names and technical terms say nothing about the language of a question.
VIETNAMESE = set("""là và có gì nào của thế bao nhiêu không các những trong cho khi theo như được sao tại vì với để
    gi nao cua bao nhieu khong cac nhung trong cho khi theo nhu duoc sao tai voi""".split())
ENGLISH = set("""what which who whom whose when where why how is are was were did does be been the a an of in on for from
    with and or by between than that this these it its can should would will has have had if you me list show give tell
    all explain describe compare""".split())


def detect(text: str) -> str | None:
    """Return vi, en, or None when unclear."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    vietnamese = sum(word in VIETNAMESE or bool(LETTERS.search(word)) for word in words)
    english = sum(word in ENGLISH for word in words)
    if vietnamese == english:
        return None
    return "vi" if vietnamese > english else "en"
