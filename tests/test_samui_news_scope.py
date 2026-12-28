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
