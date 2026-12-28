import io
import sys
import types
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch

sys.modules.setdefault("mtproto_user_client", types.SimpleNamespace(_new_client=AsyncMock()))
import samui_news_automation as publisher
import samui_news_media as media

class Repair303Tests(unittest.IsolatedAsyncioTestCase):
    async def test_updates_only_existing_target_and_verifies_new_photo(self):
        body="Спасение студента в Бангкоке\n18-летний китайский студент был освобождён."
        before=types.SimpleNamespace(raw_text=body,message=body,entities=[],photo=types.SimpleNamespace(id=1))
        after=types.SimpleNamespace(raw_text=body+"\n"+publisher._REPAIR_303_CREDIT,photo=types.SimpleNamespace(id=2))
        client=types.SimpleNamespace(get_entity=AsyncMock(return_value='channel'),get_messages=AsyncMock(side_effect=[before,after]),edit_message=AsyncMock(),disconnect=AsyncMock())
        fake_photo=io.BytesIO(b'image'); fake_photo.name='photo.jpg'
        extensions=types.ModuleType('telethon.extensions')
        extensions.html=types.SimpleNamespace(unparse=lambda msg, entities: msg)
        with patch.object(publisher,'datetime', Mock(now=Mock(return_value=datetime(2026,12,28,12,tzinfo=timezone.utc)))), patch.object(publisher,'_completed',return_value=False), patch.object(publisher.mtproto_user_client,'_new_client',AsyncMock(return_value=client)), patch.object(media,'fetch',return_value=(b'abc','image/jpeg',publisher._REPAIR_303_PHOTO)), patch.object(media,'photo',return_value=fake_photo), patch.dict(sys.modules,{'telethon.extensions':extensions}), patch.object(publisher,'_mark') as mark:
            await publisher._repair_post_303(None)
        self.assertEqual(client.edit_message.call_args.args,('channel',303))
        self.assertIn(publisher._REPAIR_303_ARTICLE,client.edit_message.call_args.kwargs['text'])
        self.assertEqual(client.get_messages.await_count,2)
        self.assertEqual(mark.call_args.args[4],303)

    async def test_refuses_unrelated_post(self):
        client=types.SimpleNamespace(get_entity=AsyncMock(return_value='channel'),get_messages=AsyncMock(return_value=types.SimpleNamespace(raw_text='Другая новость',photo=True)),edit_message=AsyncMock(),disconnect=AsyncMock())
        with patch.object(publisher,'datetime',Mock(now=Mock(return_value=datetime(2026,12,28,12,tzinfo=timezone.utc)))), patch.object(publisher,'_completed',return_value=False), patch.object(publisher.mtproto_user_client,'_new_client',AsyncMock(return_value=client)), patch.object(media,'fetch') as fetch:
            await publisher._repair_post_303(None)
        client.edit_message.assert_not_awaited()
        fetch.assert_not_called()

class Repair304Tests(unittest.IsolatedAsyncioTestCase):
    async def test_updates_target_and_only_verified_duplicate(self):
        original=types.SimpleNamespace(id=304,raw_text="Бесплатный концерт в Удонтхани",photo=True,grouped_id=1)
        duplicate=types.SimpleNamespace(id=305,raw_text="",photo=True,grouped_id=1)
        after=types.SimpleNamespace(id=304,raw_text="регион Исан, 100 бат")
        client=types.SimpleNamespace(get_entity=AsyncMock(return_value="channel"),get_messages=AsyncMock(side_effect=[original,[original,duplicate],after,None]),edit_message=AsyncMock(),delete_messages=AsyncMock(),download_media=AsyncMock(return_value=b"same"),disconnect=AsyncMock())
        with patch.object(publisher,"datetime",Mock(now=Mock(return_value=datetime(2026,12,28,12,tzinfo=timezone.utc)))), patch.object(publisher,"_completed",return_value=False),patch.object(publisher.mtproto_user_client,"_new_client",AsyncMock(return_value=client)),patch.object(media,"photo",return_value=True),patch.object(media,"_photo_signature",return_value=True),patch.object(media,"_same_photo",return_value=True),patch.object(publisher,"_mark") as mark:
            await publisher._repair_post_304(None)
        self.assertEqual(client.edit_message.call_args.args[1],304)
        client.delete_messages.assert_awaited_once_with("channel",[305],revoke=True)
        self.assertEqual(mark.call_args.args[4],304)
