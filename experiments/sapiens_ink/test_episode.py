import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import timing


class EpisodeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sample = json.loads((timing.EPISODES/'sapiens.json').read_text())
        (self.root/'sapiens.json').write_text(json.dumps(self.sample))
        episodes = patch.object(timing, 'EPISODES', self.root)
        episodes.start()
        self.addCleanup(episodes.stop)
        self.cfg = dict(ep_id='demo', series='sach_vi', format='short', engine='KorvaTTS',
                        voice='huu_dat', master='demo-60fps.mp4', aac_sha256='a'*64,
                        cuts=[0,540,1080], beats=[['bridge','Cầu'],['book','Sách']],
                        title='Demo', author='A', footer='B')
        self.source = dict(rate=44100, cuts=self.cfg['cuts'], cue_frames=[0,540],
                           captions=[['Cầu'],['Sách']])
        for key, name in [('master', self.cfg['master']), ('wav', 'huu_dat.wav'),
                          ('sync', 'sync.json')]:
            data = json.dumps(self.source).encode() if key == 'sync' else key.encode()
            (self.root/name).write_bytes(data)
            self.cfg[key+'_sha256'] = hashlib.sha256(data).hexdigest()
            if key == 'wav':
                self.source['wav_sha256'] = self.cfg['wav_sha256']

    def load(self, **changes):
        (self.root/'demo.json').write_text(json.dumps(dict(self.cfg, **changes)))
        with patch.object(timing, 'digest', return_value='a'*64):
            return timing.load('demo', self.root)[1]

    def test_independent_plan(self):
        plan = self.load()
        self.assertEqual(plan['board_beats'], [1])
        self.assertEqual(plan['captions'], self.source['captions'])

    def test_scope(self):
        for key in ('series', 'format', 'voice', 'engine', 'ep_id'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.load(**{key: 'other'})

    def test_sample_reuse(self):
        for key in ('master_sha256', 'wav_sha256', 'aac_sha256', 'sync_sha256', 'cuts'):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'Reused'):
                self.load(**{key: self.sample[key]})

    def test_tampered_sync(self):
        (self.root/'sync.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Wrong input'):
            self.load()

    def test_caption_limits(self):
        for cue in [['x'*29], ['a','b','c'], ['a'*22]]:
            source = dict(self.source, cue_frames=[0,60,540], captions=[cue,['B'],['C']])
            with self.assertRaisesRegex(ValueError, 'Unreadable'):
                timing.prepare(source, self.cfg)

    def test_fixed_cuts_and_words(self):
        for change in [dict(moves=[[540,541]]), dict(wrap={'0':['Khác']})]:
            with self.assertRaises(ValueError):
                self.load(**change)

    def test_atomic_reading_time(self):
        cfg = dict(self.cfg, ep_id='atomic_habits')
        source = dict(self.source, cue_frames=[0, 66, 540],
                      captions=[['1234567890'], ['B'], ['C']])
        with self.assertRaisesRegex(ValueError, 'Unreadable'):
            timing.prepare(source, cfg)
        source['cue_frames'][1] = 67
        timing.prepare(source, cfg)
        source['captions'][1] = ['x'*28]
        with self.assertRaisesRegex(ValueError, 'Unreadable'):
            timing.prepare(source, cfg)

    def test_atomic_omissions_only(self):
        cfg = dict(self.cfg, ep_id='atomic_habits')
        source = dict(self.source, captions=[['Hãy đổi thứ bạn thấy.'], ['B']])
        for text in ['Đổi thấy bạn.', 'Đổi điều bạn thấy.']:
            with self.assertRaisesRegex(ValueError, 'Changed words'):
                timing.prepare(source, dict(cfg, short_captions={'0': [text]}))
        plan = timing.prepare(source, dict(cfg, short_captions={'0': ['Đổi thứ bạn thấy.']}))
        self.assertEqual(plan['captions'][0], ['Đổi thứ bạn thấy.'])
