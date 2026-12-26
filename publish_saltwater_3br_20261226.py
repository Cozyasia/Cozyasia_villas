# -*- coding: utf-8 -*-
"""One-shot publication: 3BR saltwater villa, small channel. Safe to rerun."""
import asyncio, json, logging, os, re, tempfile, zipfile
from pathlib import Path
import requests
import cozy_catalog, mtproto_user_client, publication_safety, channel_publication_policy

CHANNEL='arenda_vill_samui'
ZIP_URL='https://raw.githubusercontent.com/Cozyasia/Cozyasia_villas/main/assets/saltwater_3br_20261226.zip'
DRIVE_URL='https://drive.google.com/file/d/10d_IbqgXr5_HsCwesFQModrRnUUWu1TV/view?usp=drivesdk'
MAP_URL='https://maps.app.goo.gl/scfcceKcECHEEHi68'
LOG=logging.getLogger('publish-saltwater-3br')

def caption_html(lot):
    rent=channel_publication_policy.bot_url(CHANNEL,f'rent_{lot}')
    search=channel_publication_policy.bot_url(CHANNEL,'search')
    return f'''🏡 <b>ЛОТ №{lot}</b>

💬 <b>ОПИСАНИЕ</b>
<blockquote>Уютная вилла с 3 спальнями, светлой гостиной, оборудованной кухней, террасой и собственным бассейном с солёной водой. Отличный вариант для отдыха на Самуи.</blockquote>

📍 Район: Самуи (точка на карте)
🗺 <a href="{MAP_URL}"><b>ГЕОЛОКАЦИЯ</b></a>
🏠 Тип: отдельная вилла
🛏 Спальни: 3
🏊 Бассейн: приватный, солёная вода
🛋 Гостиная и кухня
🌴 Терраса и территория у бассейна

💰 <b>УСЛОВИЯ АРЕНДЫ</b>
💵 Цена: <b>70 000 THB/мес</b> (наценка включена)
🤝 Комиссия Cozy Asia: 5 000 THB
🔐 Страховой депозит: 30 000 THB
⚡ Электричество: 7 THB/ед.
💧 Вода: 25 THB/ед.
📅 Доступна с 14 января 2027 г.

📸 <a href="{DRIVE_URL}"><b>ДОПОЛНИТЕЛЬНЫЕ ФОТО</b></a>

📝 <b>ОСТАВИТЬ ЗАЯВКУ</b>
👉 <a href="{rent}"><b>ЖМИ ЗДЕСЬ</b></a> 👈


Оператор: @cozy_asia
🔎🏡 ПОДОБРАТЬ ДРУГИЕ ВАРИАНТЫ — <a href="{search}"><b>НАПИСАТЬ БОТУ</b></a> 🤖

#АрендаСамуи #ВиллаСамуи #ВиллаСБассейном #CozyAsia'''

def text_entities(lot):
    from telethon.extensions import html
    text,entities=html.parse(caption_html(lot))
    text,entities,changed=mtproto_user_client.upgrade_text(text,entities,lot)
    if not changed: raise RuntimeError('Premium emoji conversion failed')
    publication_safety.validate_premium_caption(text,entities,lot)
    channel_publication_policy.validate_listing_caption(text,entities,lot,CHANNEL)
    if len(text.encode('utf-16-le'))//2 >1024: raise RuntimeError('Caption exceeds Telegram media caption limit')
    return text,entities

def save_sheet(lot,msg,text):
    ws=cozy_catalog.ensure_lots_sheet()
    rows=ws.get_all_values()
    headers=rows[0]
    for key in ('channel','source_url','map_url','drive_url'):
        if key not in headers: headers.append(key)
    if headers != rows[0]: ws.update('A1',[headers],value_input_option='RAW')
    record={'lot_id':str(lot),'telegram_message_id':str(msg.id),'telegram_url':f'https://t.me/{CHANNEL}/{msg.id}',
      'status':'published','тип':'вилла','район':'Самуи','спальни':'3','бассейн':'да','тип_бассейна':'приватный, солёная вода',
      'цена_месяц_thb':'70000','депозит_thb':'30000','комиссия_thb':'5000','доступность':'с 14.01.2027',
      'электричество':'7 THB/ед.','вода':'25 THB/ед.','описание':text,'channel':CHANNEL,'map_url':MAP_URL,'drive_url':DRIVE_URL}
    target=None
    for i,row in enumerate(rows[1:],2):
        data=dict(zip(headers,row))
        if data.get('lot_id')==str(lot) and data.get('channel')==CHANNEL:target=i;break
    values=[record.get(h,'') for h in headers]
    if target:ws.update(f'A{target}',[values],value_input_option='RAW')
    else:ws.append_row(values,value_input_option='RAW')

async def run():
    client=await mtproto_user_client._new_client(cozy_catalog)
    if not client:raise RuntimeError('Telethon session unavailable')
    try:
        channel=await client.get_entity(CHANNEL)
        recent=await client.get_messages(channel,limit=120)
        # Do not publish duplicate if one-shot flag is replayed.
        for m in recent:
            t=m.message or ''
            if '70 000' in t and '30 000' in t and ('солён' in t or 'солен' in t):
                lot=publication_safety.lot_from_message(m)
                result={'status':'already_published','lot':lot,'message_id':m.id,'url':f'https://t.me/{CHANNEL}/{m.id}'}
                LOG.info('SALTWATER_3BR_RESULT %s',json.dumps(result,ensure_ascii=False));return result
        lot_nums=[]
        for m in recent:
            lid=publication_safety.lot_from_message(m)
            if lid and lid.isdigit() and 1000<=int(lid)<=9999:lot_nums.append(int(lid))
        if not lot_nums:raise RuntimeError('Cannot determine next lot number from small channel')
        lot=str(max(lot_nums)+1)
        text,entities=text_entities(lot)
        with tempfile.TemporaryDirectory() as d:
            zpath=Path(d)/'images.zip'
            r=requests.get(ZIP_URL,timeout=120);r.raise_for_status();zpath.write_bytes(r.content)
            with zipfile.ZipFile(zpath) as z:
                paths=[]
                for i in range(1,11):
                    name=f'post/{i:02}.jpg';target=Path(d)/f'{i:02}.jpg';target.write_bytes(z.read(name));paths.append(str(target))
            sent=await client.send_file(channel,paths,caption=text,formatting_entities=entities,link_preview=False)
        messages=sent if isinstance(sent,list) else [sent]
        caption_msg=next((m for m in messages if m.message),None)
        if not caption_msg:raise RuntimeError('No caption message in sent album')
        verify=await client.get_messages(channel,ids=caption_msg.id)
        if publication_safety.lot_from_message(verify)!=lot:raise RuntimeError('Read-back lot mismatch')
        result={'status':'published','lot':lot,'message_id':caption_msg.id,'url':f'https://t.me/{CHANNEL}/{caption_msg.id}','photos':10}
        try:save_sheet(lot,caption_msg,verify.message)
        except Exception as exc:result['sheet_error']=str(exc);LOG.exception('Sheet sync failed')
        LOG.info('SALTWATER_3BR_RESULT %s',json.dumps(result,ensure_ascii=False))
        return result
    finally:await client.disconnect()

def run_service_mode():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',force=True)
    print('SALTWATER_3BR_RESULT='+json.dumps(asyncio.run(run()),ensure_ascii=False),flush=True)
