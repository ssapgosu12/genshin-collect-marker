import asyncio,json,threading,unittest
from pathlib import Path
from unittest.mock import AsyncMock,Mock,patch
import capture_app as app
from official_mark import RegistrationSession,classified_labels

class ReleaseTests(unittest.TestCase):
    def test_capture_delay(self):
        self.assertEqual(app.capture_delay({}),.3)
        with self.assertRaises(ValueError):app.capture_delay({'capture_delay_ms':-1})
    def test_sound_assets(self):
        bank=json.loads((app.SOUNDS/'manifest.json').read_text(encoding='utf8'))
        self.assertEqual(set(bank),{'capture'})
        clips=bank['capture']
        self.assertEqual(len(clips),5)
        for clip in clips:app.sound_path(clip)
    def test_separate_volume(self):
        values={'alert_volume':25,'capture_volume':75}
        bank=json.loads((app.SOUNDS/'manifest.json').read_text(encoding='utf8'))
        for kind,expected in [('registered',25),('error',25),('saved',75)]:
            self.assertEqual(app.clip_volume(values,app.select_sound(bank,{},kind)),expected)
    def test_puzzle_and_mora_categories(self):
        labels,_=classified_labels([{'id':186,'children':[{'id':713,'name':'Assembly Modules'}]},
                                   {'id':51,'children':[{'id':723,'name':'Regional container'}]}])
        self.assertEqual(labels,{713:'chest',723:'mora'})

class LoginTests(unittest.IsolatedAsyncioTestCase):
    async def test_connection_report_filters_private_data(self):
        import official_mark as om
        secret='PRIVATE_VALUE_987654321'
        session=RegistrationSession()
        session.open=AsyncMock()
        session.page=Mock()
        response=AsyncMock(status=200,ok=True)
        response.json.return_value={'retcode':-2004,'message':secret,'data':{'uid':secret}}
        session.page.context.request.fetch=AsyncMock(return_value=response)
        with patch.object(om,'_connection_events',om.deque(maxlen=300)):
            with self.assertRaises(RuntimeError):await session.check_connection('official')
            om.connection_event('request_error','official',RuntimeError('ENOTFOUND '+secret),cookie=secret)
            report=om.connection_report(app.APP_VERSION)
            self.assertNotIn(secret,report)
            rows=json.loads(report)['events']
            self.assertIn(200,[x.get('http') for x in rows])
            self.assertIn(-2004,[x.get('retcode') for x in rows])
            self.assertEqual(rows[-2]['category'],'enotfound')
            self.assertEqual(rows[-1]['stage'],'export')
            session.page.context.request.fetch.assert_awaited_once()

    async def test_driver_failure_uses_only_background_map_requests(self):
        import official_mark as om
        session=RegistrationSession()
        driver=Mock()
        driver.start=AsyncMock(side_effect=Exception('driver connection closed'))
        client=Mock()
        client.is_closed.return_value=False
        client.close=AsyncMock()
        with patch.object(om,'async_playwright',return_value=driver),patch.object(om,'chrome_profile_busy',return_value=False),patch.object(om,'_MapChrome',return_value=client) as chrome,patch.object(om.OfficialMap,'read',AsyncMock(return_value={1})),patch.object(om,'gamedot_request',AsyncMock(return_value={'authenticated':False})):
            self.assertTrue(await session.check_connection('official'))
            self.assertFalse(await session.check_connection('gamedot'))
            await session.close()
            client.close.assert_awaited_once()
            with self.assertRaisesRegex(Exception,'driver connection closed'):
                await session.open(visible=True)
            chrome.assert_called_once()

    async def test_closed_transport_reopens_once_and_auth_errors_do_not_retry(self):
        import official_mark as om
        closed=type('TargetClosedError',(om.PlaywrightError,),{})
        for sequence,expected in (([closed('closed'),set()],2),([closed('closed'),closed('closed')],2),
                                  ([RuntimeError('retcode=-2004')],1),([RuntimeError('HTTP 403')],1)):
            session=RegistrationSession()
            session.open=AsyncMock()
            session.close=AsyncMock()
            with patch.object(om.OfficialMap,'read',AsyncMock(side_effect=sequence)):
                if isinstance(sequence[-1],Exception):
                    with self.assertRaises(type(sequence[-1])):await session.check_connection('official')
                else:self.assertTrue(await session.check_connection('official'))
            self.assertEqual(session.open.await_count,expected)
            self.assertEqual(session.close.await_count,expected-1)

    async def test_waits_for_authenticated_read(self):
        session=RegistrationSession();session.open=AsyncMock();session.page=Mock();session.page.is_closed.return_value=False
        with patch('official_mark.OfficialMap') as client,patch('official_mark.asyncio.sleep',new_callable=AsyncMock):
            client.return_value.read=AsyncMock(side_effect=[RuntimeError('Please login'),set()])
            await session.ensure_login(threading.Event())
            self.assertEqual(client.return_value.read.await_count,2)
    async def test_closed_map_is_not_logged_in(self):
        session=RegistrationSession();session.open=AsyncMock();session.page=Mock();session.page.is_closed.return_value=True
        with self.assertRaises(RuntimeError):await session.ensure_login(threading.Event())

if __name__=='__main__':unittest.main()
