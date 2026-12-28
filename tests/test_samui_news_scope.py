import asyncio
import io
import sys
import types
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch
sys.modules.setdefault('mtproto_user_client', types.SimpleNamespace(_new_client=AsyncMock()))
import samui_news_automation as publisher
import samui_news_source_patch as sources
import samui_news_publication_policy as policy
import samui_news_media as media
import samui_news_event_dedup as dedup
import samui_news_editorial_guard as editorial

class ScopeTests(unittest.TestCase):
    def test_brand_does_not_trigger_language_rejection(self):
        caption = '<b>Новые правила въезда</b>\n🌊 Samui News — новости островов.'
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(policy.clean(caption), caption)

    def test_national_scope_requires_topic(self):
        self.assertTrue(sources._coverage_match('Thailand government announces new visa rules'))
        self.assertFalse(sources._coverage_match('Bangkok celebrity announces divorce'))
        self.assertFalse(sources._coverage_match('France government announces new visa rules'))
        self.assertTrue(sources._coverage_match('Koh Samui local festival opens today'))

    def test_local_first_with_national_reserve(self):
        now = datetime(2026, 12, 28, 11, tzinfo=timezone.utc)
        local = {"title": "Samui local festival opens today", "published": now.isoformat(), "url": "https://a.org/news/1"}
        national = {"title": "Thailand government cabinet announces new visa rules", "published": now.isoformat(), "url": "https://a.org/news/2"}
        publish, ranked = sources._should_publish_enhanced([national, local], {"posts": 0}, now)
        self.assertTrue(publish)
        self.assertEqual(ranked, [local, national])
        self.assertTrue(editorial.is_editorial_item(national))

    def test_separate_national_geographies(self):
        self.assertNotEqual(dedup.event_signature({"title":"Bangkok storm warning"}), dedup.event_signature({"title":"Phuket storm warning"}))

    def test_direct_feed_links(self):
        xml = b'<rss><channel><item><title>Thailand government announces visa rules</title><link>https://www.bangkokpost.com/thailand/general/123/test</link><pubDate>Mon, 28 Dec 2026 10:00:00 GMT</pubDate><description>Government announces visa rules.</description></item></channel></rss>'
        with patch.object(sources, 'DIRECT_FEEDS', (('Bangkok Post', 'https://www.bangkokpost.com/rss/data/thailand.xml'),)), patch.object(sources.requests, 'get', return_value=Mock(content=xml)) as get:
            items = sources._direct_candidates()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['article_url'], items[0]['url'])
        self.assertEqual(items[0]['source_kind'], 'direct_rss')

class CandidateTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_caption_does_not_stop_next_candidate(self):
        client = types.SimpleNamespace(get_entity=AsyncMock(return_value='channel'), send_file=AsyncMock(return_value=types.SimpleNamespace(id=42)), disconnect=AsyncMock())
        a={'title':'first','url':'https://a.org/news'}
        b={'title':'second','url':'https://b.org/news'}
        f=io.BytesIO(b'image'); f.name='photo.jpg'
        with patch.object(publisher.mtproto_user_client,'_new_client',AsyncMock(return_value=client)), patch.object(media,'collect',AsyncMock(side_effect=[([f],a['url']),([f],b['url'])])), patch.object(publisher,'_compose',side_effect=[policy.PublicationTextRejected('bad'), 'Новость']), patch.object(publisher,'_completed',return_value=False), patch.object(publisher,'_mark') as mark:
            await publisher._publish(None,'slot',[a,b],{'stories':publisher.MAX_STORIES_PER_DAY})
        self.assertIn(b['url'], mark.call_args.args[-1]); self.assertNotIn(a['url'],mark.call_args.args[-1])

    async def test_real_media_after_eighth_candidate_beats_earlier_card(self):
        client = types.SimpleNamespace(get_entity=AsyncMock(return_value='channel'), send_file=AsyncMock(return_value=types.SimpleNamespace(id=42)), disconnect=AsyncMock())
        items = [{'title': f'candidate {i}', 'url': f'https://a.org/news/{i}'} for i in range(10)]
        f=io.BytesIO(b'image'); f.name='photo.jpg'
        results=[([],i['url']) for i in items[:9]]+[([f],items[9]['url'])]
        with patch.object(publisher.mtproto_user_client,'_new_client',AsyncMock(return_value=client)), patch.object(media,'collect',AsyncMock(side_effect=results)) as collect, patch.object(publisher,'_compose',return_value='Новость') as compose, patch.object(publisher,'_completed',return_value=False), patch.object(publisher,'_mark') as mark, patch.object(publisher,'_fallback_post_image',return_value=f) as card:
            await publisher._publish(None,'slot',items,{'stories':publisher.MAX_STORIES_PER_DAY})
        self.assertEqual(collect.await_count,10)
        compose.assert_called_once_with([items[9]], 'slot')
        self.assertIn(items[9]['url'],mark.call_args.args[-1])
        card.assert_not_called()

    async def test_card_only_after_all_media_candidates_checked(self):
        client = types.SimpleNamespace(get_entity=AsyncMock(return_value='channel'), send_file=AsyncMock(return_value=types.SimpleNamespace(id=42)), disconnect=AsyncMock())
        items=[{'title':'first','url':'https://a.org/first'}, {'title':'second','url':'https://a.org/second'}]
        f=io.BytesIO(b'image'); f.name='photo.jpg'
        with patch.object(publisher.mtproto_user_client,'_new_client',AsyncMock(return_value=client)), patch.object(media,'collect',AsyncMock(side_effect=[([],items[0]['url']),media.MediaUnavailable('blocked')])) as collect, patch.object(publisher,'_compose',return_value='Новость') as compose, patch.object(publisher,'_completed',return_value=False), patch.object(publisher,'_mark') as mark, patch.object(publisher,'_fallback_post_image',return_value=f) as card:
            await publisher._publish(None,'slot',items,{'stories':publisher.MAX_STORIES_PER_DAY})
        self.assertEqual(collect.await_count,2)
        compose.assert_called_once_with([items[0]],'slot')
        card.assert_called_once()

    async def test_no_card_when_every_source_unavailable(self):
        client=types.SimpleNamespace(get_entity=AsyncMock(return_value='channel'), send_file=AsyncMock(), disconnect=AsyncMock())
        with patch.object(publisher.mtproto_user_client,'_new_client',AsyncMock(return_value=client)), patch.object(media,'collect',AsyncMock(side_effect=media.MediaUnavailable('blocked'))), patch.object(publisher,'_fallback_post_image') as card:
            await publisher._publish(None,'slot',[{'title':'first','url':'https://a.org/first'}],{'stories':publisher.MAX_STORIES_PER_DAY})
        card.assert_not_called()
        client.send_file.assert_not_awaited()

class FullPoolTests(unittest.TestCase):
    def test_gate_keeps_all_fresh_eligible_candidates(self):
        now=datetime(2026,12,28,11,tzinfo=timezone.utc)
        items=[{'title':f'Samui airport news report {word}', 'published':now.isoformat(), 'url':f'https://a.org/{word}'} for word in ('alpha','bravo','charlie','delta','echo','foxtrot','golf','hotel','india','juliet')]
        publish, ranked=sources._should_publish_enhanced(items,{'posts':0},now)
        self.assertTrue(publish)
        self.assertEqual(len(ranked),len(items))

class DetailedCaptionTests(unittest.TestCase):
    def test_map_link_only_for_concrete_venue(self):
        caption = "Концерт\n📍 Место: UD Town, Удонтхани"
        self.assertIn("https://www.google.com/maps/search/", publisher._with_event_map(caption))
        self.assertEqual(publisher._with_event_map("📍 Место: уточняется, Таиланд"),"📍 Место: уточняется, Таиланд")

    def test_editor_receives_article_and_event_date_requirements(self):
        api=Mock()
        api.chat.completions.create.return_value=types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content="Новость"))])
        with patch.dict(sys.modules, {"openai":types.SimpleNamespace(OpenAI=Mock(return_value=api))}):
            sources._compose_factory(publisher)([{"title":"New Year concert", "text":"Short", "article_text":"31 December, 100 baht after 7pm"}],"slot")
        prompt=api.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("31 December, 100 baht after 7pm",prompt)
        self.assertIn("дату мероприятия (не дату публикации)",prompt)
        self.assertIn("2–4 информативных предложения",prompt)
