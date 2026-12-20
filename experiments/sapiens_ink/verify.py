"""Check the actual mux, video timestamps, caption bounds and copied voice."""
from pathlib import Path
import json
import subprocess
import sys
from timing import FPS, load, digest


def probe(video, stream, keys):
    return json.loads(subprocess.check_output(
        ['ffprobe', '-v', 'error', '-select_streams',stream,
         '-show_entries',keys,'-of','json',str(video)]))


def verify(episode, master, output):
    cfg, expected = load(episode, master)
    video = output / (cfg['master'].removesuffix('-60fps.mp4') + '-ink-1080p60.mp4')
    plan = json.loads((output/'plan.json').read_text())
    if json.loads(json.dumps(expected)) != plan:
        raise ValueError('Unexpected plan')
    info=probe(video,'v:0','stream=width,height,duration,avg_frame_rate:packet=pts_time')
    stream=info['streams'][0]
    if (stream['width'],stream['height'],stream['avg_frame_rate']) != (1080,1920,'60/1'):
        raise ValueError('Unexpected video format')
    pts=sorted(float(p['pts_time']) for p in info['packets'])
    if len(pts)!=plan['cuts'][-1] or any(abs(t-i/FPS)>1e-6 for i,t in enumerate(pts)):
        raise ValueError('Irregular presentation times')
    audio=probe(video,'a:0','stream=duration')['streams'][0]
    delta=abs(float(stream['duration'])-float(audio['duration']))
    voice=digest(video)
    if voice!=cfg['aac_sha256'] or delta>1/FPS:
        raise ValueError('Voice mismatch or duration discrepancy')
    print(json.dumps(dict(video=stream,frames=len(pts),audio=voice,
                          delta_s=round(delta,6),max_cps=max(plan['cps'])),indent=2))


if __name__=='__main__':
    verify(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
