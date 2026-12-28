# -*- coding: utf-8 -*-
"""Strict editorial gate for Samui News.

The news channel is editorial, not a classifieds surface. This module blocks
commercial offers (rentals, sales, promotions and service ads) and removes the
old permissive rule that treated any long post from a regional chat as news.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
import time

log = logging.getLogger("samui-news-editorial-guard")

_COMMERCIAL_SOURCE_RE = re.compile(
    r"(?:объявлен|барахолк|недвижим|аренд[аы]\s+(?:вилл|дом|авто|байк)|"
    r"rentals?|property|real\s+estate|marketplace|classifieds?|buy\s*&?\s*sell|"
    r"куплю|продам|сдам|ให้เช่า|ซื้อขาย)",
    re.I,
)

_STRONG_OFFER_RE = re.compile(
    r"(?:\bfor\s+rent\b|\bfor\s+sale\b|\bavailable\s+for\s+rent\b|"
    r"\brent(?:al)?\s+(?:car|cars|bike|bikes|motorbike|motorbikes|scooter|villa|house|condo|room)\b|"
    r"\b(?:car|bike|motorbike|scooter|villa|house|condo|room)\s+rental\b|"
    r"\b(?:villa|house|condo|room|car|bike|motorbike|scooter)\s+for\s+rent\b|"
    r"аренда\s+(?:авто|автомобил|машин|байк|мото|скутер|вилл|дом|квартир|апартамент|студи|комнат)|"
    r"(?:вилл|дом|квартир|апартамент|студи|комнат|авто|машин|байк|мото|скутер).{0,40}(?:в\s+аренду|сда[её]тся|сдам)|"
    r"(?:прода[её]тся|продам).{0,50}(?:вилл|дом|квартир|авто|машин|байк|мото|земл)|"
    r"(?:вилл|дом|квартир|авто|машин|байк|мото|земл).{0,50}(?:прода[её]тся|продам)|"
    r"ให้เช่า|ขาย(?:บ้าน|รถ|ที่ดิน|คอนโด))",
    re.I | re.S,
)

_PRICE_PERIOD_RE = re.compile(
    r"(?:\d[\d\s.,]*\s*(?:thb|บาท|бат)|฿\s*\d[\d\s.,]*)"
    r"\s*(?:/|за\s+|per\s+)?(?:day|daily|night|month|monthly|день|сутк\w*|ноч\w*|мес\w*|วัน|คืน|เดือน)\b",
    re.I,
)

_MARKETING_RE = re.compile(
    r"(?:скидк|акци[яи]|промо|promotion|promo\b|book\s+now|заброниру|"
    r"пишите\s+в\s+(?:лич|лс)|whatsapp|line\s*[:@]|commission|комисси|deposit|депозит|"
    r"предлагается|предлагаем|свободн[аоы]\s+(?:с|на)|available\s+(?:now|from)|"
    r"цена\s+от|стоимость\s+от|от\s+\d[\d\s.,]*\s*(?:thb|бат|฿))",
    re.I,
)

_ASSET_OR_SERVICE_RE = re.compile(
    r"(?:вилл|дом\b|квартир|апартамент|студи|комнат|кондо|недвижим|"
    r"авто|автомобил|машин|байк|мото|скутер|трансфер|такси|экскурс|тур\b|"
    r"villa|house|condo|apartment|room|property|real\s+estate|car\b|cars\b|"
    r"bike|motorbike|scooter|transfer|taxi|tour\b|บริการ|บ้าน|รถ|มอเตอร์ไซค์|คอนโด)",
    re.I,
)

_NEWS_EVENT_RE = re.compile(
    r"(?:earthquake|tremor|seismic|warning|storm|flood|landslide|accident|crash|collision|"
    r"fire|blaze|explosion|police|arrest|charged|investigat|missing|rescue|drown|death|killed|injured|"
    r"immigration|visa|law\b|regulation|government|cabinet|election|parliament|prime minister|economy|exchange rate|municipal|authorit|court|airport|flight|ferry|"
    r"boat\b|pier|road|traffic|closure|closed|reopen|resum|cancel|power\s+outage|water\s+outage|"
    r"electricity|weather|festival|public\s+event|tourism|tourist\s+arrivals?|statistics|record\s+number|"
    r"environment|pollution|beach\s+cleanup|waste|hospital|public\s+health|school|official|"
    r"землетряс|сейсм|предупреж|шторм|наводнен|ополз|авари|дтп|столкнов|пожар|взрыв|"
    r"полици|задерж|арест|обвин|расслед|пропал|розыск|спас|утон|погиб|ранен|"
    r"иммигра|виз|закон|регламент|правил|постановлен|власт|правительств|выбор|парламент|премьер|экономик|курс бат|администрац|суд|аэропорт|рейс|паром|"
    r"лодк|пирс|дорог|движен|перекры|закры|возобнов|отмен|электр|отключ|водоснаб|погод|"
    r"фестивал|мероприят|туризм|турист(?:ов|ы)|статист|рекорд|эколог|загрязнен|пляж|мусор|"
    r"больниц|госпитал|здравоохран|школ|официальн|"
    r"แผ่นดินไหว|พายุ|น้ำท่วม|ดินถล่ม|อุบัติเหตุ|ไฟไหม้|ระเบิด|ตำรวจ|จับกุม|สอบสวน|สูญหาย|"
    r"กู้ภัย|เสียชีวิต|บาดเจ็บ|ตรวจคนเข้าเมือง|วีซ่า|กฎหมาย|รัฐบาล|คณะรัฐมนตรี|เลือกตั้ง|รัฐสภา|นายก|เศรษฐกิจ|ค่าเงินบาท|เทศบาล|ศาล|สนามบิน|เที่ยวบิน|"
    r"เรือเฟอร์รี่|ท่าเรือ|ถนน|จราจร|ปิด|เปิดใหม่|ยกเลิก|ไฟฟ้าดับ|น้ำประปา|อากาศ|เทศกาล|"
    r"ท่องเที่ยว|สิ่งแวดล้อม|โรงพยาบาล|โรงเรียน|ประกาศ)",
    re.I,
)

_OPENING_WORD_RE = re.compile(
    r"(?:opened|opening|launch(?:ed)?|inaugurat|открыл(?:ся|ась|ось|ись)?|открытие|запустил|запуск|เปิด(?:ตัว|ให้บริการ)?|เปิดใหม่)",
    re.I,
)
_SIGNIFICANT_PLACE_RE = re.compile(
    r"(?:hotel|resort|restaurant|hospital|clinic|school|pier|airport|terminal|road|bridge|mall|museum|"
    r"отел|гостиниц|резорт|ресторан|госпитал|больниц|клиник|школ|пирс|аэропорт|терминал|дорог|мост|"
    r"торгов(?:ый|ого)\s+центр|музе|โรงแรม|รีสอร์ท|ร้านอาหาร|โรงพยาบาล|โรงเรียน|ท่าเรือ|สนามบิน|ถนน|สะพาน|ห้าง)",
    re.I,
)


# Local visits, appearances, cultural projects and events may include celebrities.
# An unrelated relationship story must not qualify just because an island is mentioned.
_LOCAL_RE = re.compile(r"สมุย|สุราษฎร์ธานี|พะงัน|เกาะเต่า|samui|surat\s*thani|phangan|koh\s*tao|самуи|сурат\w*тани|панган|ко\s*тао", re.I)
_LOCAL_VISIT_RE = re.compile(r"ทริป|เดินทาง|เที่ยว|เยือน|พักผ่อน|ร่วมงาน|ถ่ายทำ|คอนเสิร์ต|จัดงาน|visit|trip|vacation|travel|filming|concert|perform|arriv|приеха|прилет|посет|поезд|отдых|съ[её]м|концерт|выступ|фестивал", re.I)
_CELEBRITY_RE = re.compile(r"ดารา|นักแสดง|นักร้อง|นางเอก|พระเอก|คนดัง|celebrity|actor|actress|singer|star\b|знаменит|акт[её]р|актрис|пев[её]ц|певиц|артист|блогер|звезд", re.I)
_GOSSIP_RE = re.compile(r"เลิก|หย่า|แฟนใหม่|นอกใจ|ความรัก|ดราม่า|breakup|divorce|cheat|affair|relationship|расстал|развод|измен[аи]|роман|личн\w* жизн|скандал", re.I)


_INCIDENTAL_RE = re.compile(r"previously|formerly|used to|in the past|last year|ранее|когда-то|в прошлом|เคย|ก่อนหน้านี้", re.I)

def _local_activity(text):
    # The activity and the region must be close, not merely a location in a footer.
    return any(abs(a.start() - b.start()) <= 100 and not _INCIDENTAL_RE.search(text[max(0, min(a.start(), b.start()) - 25):max(a.end(), b.end())])
               for a in _LOCAL_RE.finditer(text) for b in _LOCAL_VISIT_RE.finditer(text))


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def is_commercial_source(source_name: str) -> bool:
    return bool(_COMMERCIAL_SOURCE_RE.search(_norm(source_name)))


def is_commercial_offer(text: str, source_name: str = "") -> bool:
    text = _norm(text)
    if is_commercial_source(source_name):
        return True
    if _STRONG_OFFER_RE.search(text):
        return True
    has_asset = bool(_ASSET_OR_SERVICE_RE.search(text))
    has_period_price = bool(_PRICE_PERIOD_RE.search(text))
    has_marketing = bool(_MARKETING_RE.search(text))
    return has_asset and (has_period_price or has_marketing)


def is_editorial_news_text(text: str, source_name: str = "") -> bool:
    text = _norm(text)
    if len(text) < 25:
        return False
    if is_commercial_offer(text, source_name):
        return False
    if _CELEBRITY_RE.search(text) or _GOSSIP_RE.search(text):
        if _local_activity(text):
            return True
        if _GOSSIP_RE.search(text):
            return False
    if _NEWS_EVENT_RE.search(text):
        return True
    if _local_activity(text):
        return True
    return bool(_OPENING_WORD_RE.search(text) and _SIGNIFICANT_PLACE_RE.search(text))


def is_editorial_item(item: dict) -> bool:
    title = _norm(item.get("title", ""))
    if (_CELEBRITY_RE.search(title) or _GOSSIP_RE.search(title)) and _GOSSIP_RE.search(title) and not _local_activity(title) and not (_LOCAL_RE.search(title) and _NEWS_EVENT_RE.search(title)):
        return False
    text = " ".join(
        x for x in (item.get("title", ""), item.get("text", "")) if x
    )
    return is_editorial_news_text(text, item.get("source_name", ""))


def _parse_message_ids(raw: str) -> list[int]:
    ids: list[int] = []
    for token in re.split(r"[;,\s]+", raw or ""):
        if not token.isdigit():
            continue
        value = int(token)
        if value > 0 and value not in ids:
            ids.append(value)
    return ids


async def _delete_retracted_messages(mt, catalog, channel: str, message_ids: list[int]):
    client = await mt._new_client(catalog)
    if not client:
        raise RuntimeError("MTProto session unavailable for Samui News retraction")
    try:
        entity = await client.get_entity(channel)
        await client.delete_messages(entity, message_ids, revoke=True)
        log.info("Retracted Samui News messages: channel=%s ids=%s", channel, message_ids)
    finally:
        await client.disconnect()


def _schedule_retractions(mt, catalog, channel: str):
    message_ids = _parse_message_ids(os.environ.get("SAMUI_NEWS_RETRACT_MESSAGE_IDS", ""))
    if not message_ids:
        return

    def worker():
        time.sleep(5)
        try:
            asyncio.run(_delete_retracted_messages(mt, catalog, channel, message_ids))
        except Exception:
            log.exception("Could not retract Samui News messages: ids=%s", message_ids)

    threading.Thread(target=worker, name="samui-news-retract", daemon=True).start()


async def _repair_paris_post(client, channel, unparse):
    """Repair only the reported post. Preserve the caption, links and original photo."""
    from samui_news_publication_policy import normalize_names
    from samui_news_media import photo, _photo_signature, _same_photo
    if str(channel).lstrip("@").lower() != "samui_news_ru":
        return
    entity = await client.get_entity(channel)
    target = await client.get_messages(entity, ids=299)
    if not target:
        return
    group = getattr(target, "grouped_id", None)
    if group:
        neighbors = await client.get_messages(entity, ids=list(range(295, 304)))
        members = [m for m in neighbors if m and m.grouped_id == group]
    else:
        members = [target]
    caption = next((m for m in members if re.search(r"(?:Париж|Парис|Перис|Пэрис)\s+Хилтон", getattr(m, "raw_text", "") or "", re.I)), None)
    if not caption:
        return
    original = unparse(caption.raw_text, caption.entities or [])
    corrected = normalize_names(original)
    if corrected != original:
        await client.edit_message(entity, caption.id, corrected, parse_mode="html")
        log.info("Samui News Paris Hilton caption corrected mid=%s", caption.id)
    if len(members) != 2 or not all(getattr(m, "photo", None) for m in members):
        return
    duplicate = next(m for m in members if m.id != caption.id)
    if getattr(duplicate, "raw_text", ""):
        return
    a = photo(await client.download_media(caption, file=bytes))
    b = photo(await client.download_media(duplicate, file=bytes))
    if a and b and _same_photo(_photo_signature(a), _photo_signature(b)):
        # Keep the caption-bearing message. Only delete the verified duplicate.
        await client.delete_messages(entity, [duplicate.id], revoke=True)
        log.info("Samui News Paris Hilton duplicate photo removed mid=%s kept=%s", duplicate.id, caption.id)
    else:
        log.info("Samui News Paris Hilton duplicate removal deferred: image comparison uncertain")


def _schedule_paris_repair(mt, catalog, channel):
    async def repair():
        from telethon.extensions.html import unparse
        client = await mt._new_client(catalog)
        if client:
            try:
                await _repair_paris_post(client, channel, unparse)
            finally:
                await client.disconnect()
    def worker():
        time.sleep(8)
        try:
            asyncio.run(repair())
        except Exception:
            log.exception("Samui News Paris Hilton post repair failed")
    threading.Thread(target=worker, name="samui-news-paris-repair", daemon=True).start()


def apply(news, source_patch, mt, catalog):
    """Install strict editorial filtering after the regional source patch."""
    if getattr(news, "_EDITORIAL_GUARD_V1", False):
        return
    news._EDITORIAL_GUARD_V1 = True

    source_patch._looks_newsworthy = is_editorial_news_text

    original_fetch = news._fetch_candidates
    original_compose = news._compose

    def strict_fetch():
        items = original_fetch()
        kept = [item for item in items if is_editorial_item(item)]
        blocked = len(items) - len(kept)
        if blocked:
            log.info("Editorial guard blocked %s non-news/commercial candidates", blocked)
        return kept

    def strict_compose(items, slot):
        kept = [item for item in items if is_editorial_item(item)]
        if not kept:
            raise RuntimeError("Editorial guard rejected all Samui News candidates")
        from samui_news_publication_policy import clean
        return clean(original_compose(kept, slot))

    news._fetch_candidates = strict_fetch
    news._compose = strict_compose
    _schedule_retractions(mt, catalog, news.CHANNEL)
    _schedule_paris_repair(mt, catalog, news.CHANNEL)
    log.info("Samui News strict editorial guard enabled: classifieds/rentals/sales/promotions blocked")

