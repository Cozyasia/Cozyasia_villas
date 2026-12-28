"""Samui News final publication gate."""
import html
import os
import re

THAI = re.compile("[\u0e00-\u0e7f]")
URL = re.compile(r"https?://[^\s<>]+|www\.[^\s<>]+", re.I)
SOURCE = re.compile(r"^\s*(?:Источник|Источники|Source|Sources)\s*:", re.I)
ENGLISH = re.compile(r"\b[A-Za-z]{3,}(?:[ -]+[A-Za-z]{3,})+\b")

class PublicationTextRejected(ValueError):
    """The candidate caption failed editorial checks; another can be tried."""


def _foreign_text(text):
    visible = html.unescape(re.sub(r"<[^>]+>", "", text))
    visible = re.sub(r"\bSamui News\b", "", visible, flags=re.I)
    return bool(THAI.search(visible) or ENGLISH.search(visible))


def normalize_names(text):
    """Use established Russian spellings of personal names, not city translations."""
    # Also covers compact hashtag variants without touching references to Paris as a city.
    return re.sub(r"(?<![А-Яа-яЁё])(?:Париж|Парис|Перис)([ \u00a0_-]*)(Хилтон)", r"Пэрис\1\2", text, flags=re.I)


def clean(text):
    text = re.sub(r"<a\b[^>]*>(.*?)</a>", r"\1", text, flags=re.I | re.S)
    text = "\n".join(line for line in text.splitlines() if not SOURCE.match(html.unescape(re.sub(r"<[^>]+>", "", line))))
    text = URL.sub("", text).strip()
    if _foreign_text(text):
        from openai import OpenAI
        response = OpenAI(api_key=os.environ.get("OPENAI_API_KEY")).chat.completions.create(
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            temperature=0,
            messages=[{"role": "user", "content": "Перепиши весь текст на естественном литературном русском языке для русскоязычного новостного Telegram-канала. Переводи тайские и английские предложения непосредственно на русский, без английского оригинала и без дублирования переводов в скобках. Имена людей передавай в устоявшемся русском написании, не переводи их как нарицательные слова или географические названия: Paris Hilton — Пэрис Хилтон, не Париж Хилтон. Географические названия и названия организаций передавай по-русски; исходное написание допускается только для короткого официального имени, если без него нельзя идентифицировать объект. Заголовок, основной текст, подписи и хэштеги должны быть русскоязычными. Удали англоязычные дубли и машинные конструкции. Не добавляй фактов, ссылок или источников. Сохрани HTML b/i и хэштеги. Верни только текст.\n" + text}],
        )
        text = (response.choices[0].message.content or "").strip()
        text = "\n".join(line for line in text.splitlines() if not SOURCE.match(html.unescape(re.sub(r"<[^>]+>", "", line))))
        text = URL.sub("", text).strip()
    text = normalize_names(text)
    visible = html.unescape(re.sub(r"<[^>]+>", "", text))
    # Never publish untranslated English headlines or sentences.
    # Short official names and isolated proper nouns are permitted.
    if _foreign_text(text) or URL.search(text) or not visible.strip() or len(visible) > 900:
        raise PublicationTextRejected("Samui News: caption failed language, URL, length or empty-text checks")
    return text

