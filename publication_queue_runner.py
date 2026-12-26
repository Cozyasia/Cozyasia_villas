"""Google Sheets publication queue runner; explicit manual execution only."""
import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path
import requests
import re
from google.auth.transport.requests import Request as AuthRequest
from google.oauth2.service_account import Credentials
from telethon.extensions import html as telethon_html
import cozy_catalog
import mtproto_user_client
import publication_safety

LOG = logging.getLogger("cozy-publication-queue")
SHEET = "PublicationQueue"
EXPECTED = ("lot", "status", "caption_html", "photo_drive_ids", "telegram_url", "error", "updated_at", "channel")

def _sheet():
    try:
        _raw_creds = json.loads(os.environ.get("GOOGLE_CREDS_JSON", "{}"))
        LOG.info("QUEUE_SERVICE_ACCOUNT_EMAIL %s", _raw_creds.get("client_email", ""))
    except Exception:
        pass
    return cozy_catalog._client().open_by_key(cozy_catalog.SHEET_ID).worksheet(SHEET)

def _photo_paths(ids, directory):
    creds = Credentials.from_service_account_info(
        json.loads(os.environ["GOOGLE_CREDS_JSON"]),
        scopes=["https://www.googleapis.com/auth/drive.readonly"])
    creds.refresh(AuthRequest())
    result = []
    for i, fid in enumerate(ids, 1):
        response = requests.get(
            "https://www.googleapis.com/drive/v3/files/" + fid,
            params={"alt": "media"},
            headers={"Authorization": "Bearer " + creds.token},
            timeout=90)
        response.raise_for_status()
        path = Path(directory) / ("%02d.mp4" % i if response.headers.get("Content-Type", "").lower().startswith("video/") or response.content[4:8] == b"ftyp" else "%02d.jpg" % i)
        path.write_bytes(response.content)
        if path.suffix == ".jpg":
            from PIL import Image, ImageOps
            import io
            with Image.open(io.BytesIO(response.content)) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((1920, 1920))
                im.save(path, format="JPEG", quality=86, optimize=True)
        if path.stat().st_size < 10000:
            raise RuntimeError("Invalid photo " + str(i))
        result.append(str(path))
    return result

async def _publish(lot, caption, ids, channel_name, replace=False):
    client = await mtproto_user_client._new_client(cozy_catalog)
    if client is None:
        raise RuntimeError("MTProto session unavailable")
    try:
        channel = await client.get_entity(channel_name)
        recent = await client.get_messages(channel, limit=300)
        matches = [msg for msg in recent if publication_safety.lot_from_message(msg) == lot or re.search(r"(?i)(?:лот|lot)\s*[№#]?\s*" + re.escape(lot) + r"(?!\d)", getattr(msg, "message", "") or "")]
        if matches and not replace:
            return "https://t.me/" + channel_name + "/" + str(matches[0].id), "already"
        if matches and replace:
            await client.delete_messages(channel, [msg.id for msg in matches])
            LOG.info("QUEUE_REPLACED_OLD_MESSAGES lot=%s count=%s", lot, len(matches))
        text, entities = telethon_html.parse(caption)
        text, entities, upgraded = mtproto_user_client.upgrade_text(text, entities, lot)
        if not upgraded:
            raise RuntimeError("Premium emoji upgrade failed")
        if len(text.encode("utf-16-le")) // 2 > 1024:
            raise RuntimeError("Telegram album caption exceeds 1024 UTF-16 units")
        with tempfile.TemporaryDirectory(prefix="cozy-queue-") as directory:
            photos = await asyncio.to_thread(_photo_paths, ids, directory)
            sent = await client.send_file(channel, photos, caption=text, formatting_entities=entities, supports_streaming=True)
        messages = sent if isinstance(sent, list) else [sent]
        if len(messages) != 10:
            raise RuntimeError("Expected 10 media items, got " + str(len(messages)))
        caption_msg = next((m for m in messages if getattr(m, "message", None)), messages[0])
        verify = await client.get_messages(channel, ids=caption_msg.id)
        if verify is None or not (publication_safety.lot_from_message(verify) == lot or re.search(r"(?i)(?:лот|lot)\s*[№#]?\s*" + re.escape(lot) + r"(?!\d)", getattr(verify, "message", "") or "")):
            LOG.warning("Telegram album sent but caption readback mismatch; message_id=%s lot=%s", caption_msg.id, lot)
            return "https://t.me/" + channel_name + "/" + str(caption_msg.id), "sent_unverified"
        return "https://t.me/" + channel_name + "/" + str(caption_msg.id), "published"
    finally:
        await client.disconnect()


async def _renumber(lot, caption, url, channel_name, expected_old):
    """Edit a specific existing album caption in place, never send/delete media."""
    from types import SimpleNamespace
    from telethon.errors import MessageNotModifiedError
    import channel_bot_routing as routing
    match = re.fullmatch(r"https://t\.me/([A-Za-z0-9_]+)/(\d+)", url)
    if not match or match[1].lower() != routing.normalize_channel(channel_name):
        raise RuntimeError("Renumber requires an exact URL in the selected channel")
    channel_name = routing.normalize_channel(channel_name)
    if not lot.isdigit() or not expected_old.isdigit() or lot == expected_old:
        raise RuntimeError("Renumber requires distinct numeric old and new lots")
    mid = int(match[2])
    text, entities = telethon_html.parse(caption)
    text, entities, upgraded = mtproto_user_client.upgrade_text(text, entities, lot)
    rent = routing.bot_url(channel_name, routing.rent_payload(channel_name, mid, lot))
    search = routing.bot_url(channel_name, "search")

    def validate(msg):
        ents = getattr(msg, "entities", None) or []
        if publication_safety.lot_from_message(msg) != lot:
            raise RuntimeError("Renumbered premium header mismatch")
        if sum(type(e).__name__ == "MessageEntityCustomEmoji" for e in ents) < 21 + len(lot):
            raise RuntimeError("Renumbered premium emojis missing")
        urls = {getattr(e, "url", None) for e in ents}
        if rent not in urls or search not in urls:
            raise RuntimeError("Channel-specific CTA links missing")
        if f"укажите лот {lot} и даты" not in msg.message:
            raise RuntimeError("Renumbered operator line missing")

    if not upgraded or len(text.encode("utf-16-le")) // 2 > 1024:
        raise RuntimeError("Renumber caption formatting or length invalid")
    validate(SimpleNamespace(message=text, entities=entities))
    client = await mtproto_user_client._new_client(cozy_catalog)
    if client is None:
        raise RuntimeError("MTProto session unavailable")
    try:
        channel = await client.get_entity(channel_name)
        current = await client.get_messages(channel, ids=mid)
        if not current or not getattr(current, "grouped_id", None) or not getattr(current, "media", None):
            raise RuntimeError("Target is not an existing album caption")
        old = publication_safety.lot_from_message(current)
        if old not in (expected_old, lot):
            raise RuntimeError("Target lot changed; refusing edit")
        recent = await client.get_messages(channel, limit=300)
        if any(m.id != mid and publication_safety.lot_from_message(m) == lot for m in recent):
            raise RuntimeError("New lot already occupied in this channel")
        if old != lot:
            await publication_safety.assert_next_lot(client, channel, lot, exclude_ids={mid})
        try:
            await client.edit_message(channel, mid, text, formatting_entities=entities, link_preview=False)
        except MessageNotModifiedError:
            pass
        verify = await client.get_messages(channel, ids=mid)
        if not verify or verify.id != mid or verify.grouped_id != current.grouped_id or verify.message != text:
            raise RuntimeError("Renumber readback mismatch; inspect original post before retry")
        validate(verify)
        return url, "renumbered"
    finally:
        await client.disconnect()


def run_once():
    ws = _sheet()
    values = ws.get_all_values()
    if not values or tuple(values[0][:8]) != EXPECTED:
        raise RuntimeError("PublicationQueue header mismatch")
    for row_number, raw in enumerate(values[1:], 2):
        row = (raw + [""] * 8)[:8]
        lot, status, caption, photo_ids, url, error, updated, channel = row
        if status == "failed" and "Telegram readback failed" in error:
            client = None
            try:
                async def _reconcile():
                    c = await mtproto_user_client._new_client(cozy_catalog)
                    if c is None:
                        raise RuntimeError("MTProto session unavailable")
                    try:
                        entity = await c.get_entity(channel)
                        for idx, m in enumerate(await c.get_messages(entity, limit=300)):
                            if idx < 25:
                                LOG.info("QUEUE_RECON_SCAN id=%s media=%s caption=%r", m.id, bool(m.media), (m.message or "")[:95])
                            if publication_safety.lot_from_message(m) == lot or re.search(r"(?i)(?:лот|lot)\s*[№#]?\s*" + re.escape(lot) + r"(?!\d)", getattr(m, "message", "") or ""):
                                return "https://t.me/" + channel + "/" + str(m.id)
                    finally:
                        await c.disconnect()
                found = asyncio.run(_reconcile())
                if not found:
                    LOG.warning("QUEUE_RECON_NOT_FOUND lot=%s channel=%s", lot, channel)
                if found:
                    ws.update_cell(row_number, 5, found)
                    ws.update_cell(row_number, 6, "reconciled_after_readback_error")
                    ws.update_cell(row_number, 2, "published")
            except Exception:
                LOG.exception("Reconciliation failed for lot %s", lot)
            continue
        if status not in ("ready", "replace", "renumber"):
            continue
        if not lot or not channel or not caption:
            ws.update_cell(row_number, 6, "Missing required queue data")
            ws.update_cell(row_number, 2, "failed")
            continue
        ids = [x.strip() for x in photo_ids.split(",") if x.strip()]
        if status != "renumber" and len(ids) != 10:
            ws.update_cell(row_number, 6, "Expected 10 Drive photo IDs")
            ws.update_cell(row_number, 2, "failed")
            continue
        ws.update_cell(row_number, 2, "processing")
        try:
            if status == "renumber":
                link, outcome = asyncio.run(_renumber(lot, caption, url, channel, error))
            else:
                link, outcome = asyncio.run(_publish(lot, caption, ids, channel, replace=(status == "replace")))
            ws.update_cell(row_number, 5, link)
            ws.update_cell(row_number, 6, outcome)
            ws.update_cell(row_number, 2, "published")
            LOG.info("QUEUE_PUBLICATION_RESULT lot=%s url=%s outcome=%s", lot, link, outcome)
        except Exception as exc:
            LOG.exception("Queue publication failed for lot %s", lot)
            ws.update_cell(row_number, 6, str(exc)[:400])
            ws.update_cell(row_number, 2, "failed")
            raise

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_once()
