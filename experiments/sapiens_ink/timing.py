"""Validated episode inputs shared by render and verification."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import subprocess

FPS = 60
BOARD = {'money', 'network', 'bridge', 'charge', 'progress'}
PROPS = {'book', 'elephant', 'company', 'question', 'answer', 'phone', 'pillow', 'reading', 'bookmark'}
EPISODES = Path(__file__).resolve().parent / 'episodes'


def digest(path):
    return subprocess.check_output(
        ['ffmpeg','-v','error','-i',str(path),'-map','0:a:0',
         '-c:a','copy','-f','hash','-'],text=True).strip().removeprefix('SHA256=')


def load(ep_id, master):
    if not re.fullmatch(r'[a-z0-9_-]+', ep_id):
        raise ValueError('Invalid episode ID')
    cfg = json.loads((EPISODES / (ep_id + '.json')).read_text())
    if (cfg['ep_id'], cfg['series'], cfg['format'], cfg['engine'], cfg['voice']) != (
            ep_id, 'sach_vi', 'short', 'KorvaTTS', 'huu_dat'):
        raise ValueError('Only sach_vi Shorts with KorvaTTS Hữu Đạt')
    if Path(cfg['master']).name != cfg['master'] or not cfg['master'].endswith('-60fps.mp4'):
        raise ValueError('Expected a local MP4 filename')
    if ep_id != 'sapiens':
        sample = json.loads((EPISODES / 'sapiens.json').read_text())
        for key in ('master_sha256', 'wav_sha256', 'aac_sha256', 'sync_sha256', 'cuts'):
            if cfg[key] == sample[key]:
                raise ValueError('Reused Sapiens input: ' + key)
    video = master / cfg['master']
    for path, key in [(video, 'master'), (master/'huu_dat.wav', 'wav'), (master/'sync.json', 'sync')]:
        with path.open('rb') as src:
            if hashlib.file_digest(src, 'sha256').hexdigest() != cfg[key + '_sha256']:
                raise ValueError(f'Wrong input: {path}')
    if digest(video) != cfg['aac_sha256']:
        raise ValueError('Wrong AAC')
    source = json.loads((master/'sync.json').read_text())
    if source['wav_sha256'] != cfg['wav_sha256'] or source['rate'] != 44100:
        raise ValueError('Wrong sync WAV')
    return cfg, prepare(source, cfg)


def prepare(source, cfg):
    plan = deepcopy(source)
    times, lines = plan['cue_frames'], plan['captions']
    cuts = plan['cuts']
    if (cuts != cfg['cuts'] or len(cuts) < 2 or cuts[0] != 0 or cuts[-1] > 60*FPS
            or any(type(f) is not int for f in cuts + times)
            or cuts != sorted(set(cuts)) or not times or times[0] != 0
            or len(cfg['beats']) != len(cuts)-1):
        raise ValueError('Invalid episode timeline')
    boards = []
    for i, (kind, label) in enumerate(cfg['beats'], 1):
        if kind not in BOARD | PROPS or not label.strip():
            raise ValueError('Invalid beat')
        if kind in BOARD:
            boards.append(i)
    if not boards or len(boards) == len(cfg['beats']):
        raise ValueError('Select board beats matching narration')
    for old, new in cfg.get('moves', []):
        if old in cuts or type(new) is not int:
            raise ValueError('Invalid cue move')
        times[times.index(old)] = new
    for index, cue in cfg.get('wrap', {}).items():
        lines[int(index)] = cue
    if len(times) != len(lines) or not set(plan['cuts'][:-1]).issubset(times):
        raise ValueError("Cue count or scene alignment mismatch")
    short = cfg.get('short_captions', {})
    for index, cue in short.items():
        if (cfg['ep_id'] != 'atomic_habits' or index not in {str(i) for i in range(len(lines))}
                or index in cfg.get('wrap', {})):
            raise ValueError('Invalid short caption index')
        lines[int(index)] = cue
    rates = []
    for i, (a,b) in enumerate(zip(times,times[1:]+[plan['cuts'][-1]])):
        cue = lines[i]
        if not isinstance(cue, list) or not cue or any(not v.strip() or len(v.splitlines()) != 1 for v in cue):
            raise ValueError('Invalid caption')
        text = ' '.join(cue)
        original = ' '.join(source['captions'][i])
        if str(i) in short:
            # Only omit words. Keep the narration and its anchors intact.
            words = iter(re.findall(r'\w+', original.casefold()))
            shown = re.findall(r'\w+', text.casefold())
            if not shown or any(word not in words for word in shown):
                raise ValueError(f"Changed words in cue {i}")
        elif text != original:
            raise ValueError(f"Changed words in cue {i}")
        if cfg['ep_id'] == 'atomic_habits':
            required_frames = 4 * len(''.join(text.split())) + 27  # 60 fps, 15 chars/s + 450 ms
            if b-a < required_frames or max(map(len, cue)) > 27:
                raise ValueError(f"Unreadable cue {i} at frame {a}")
        if b<=a or len(cue)>2 or max(map(len,cue))>28 or len(text)*FPS>21*(b-a):
            raise ValueError(f"Unreadable cue {i} at frame {a}")
        rates.append(round(len(text)*FPS/(b-a), 3))
    plan.update(fps=FPS, cps=rates, board_beats=boards)
    return plan
