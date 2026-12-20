"""Run explicitly against the existing master. Nothing is written into its directory."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from timing import load, BOARD

BASE = Path(__file__).resolve().parent


def checked(path, sha):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"Wrong input: {path}")
    return data


def ink(lemo):
    # Lemo-Opuscar 439b98a. Keep the original library untouched.
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        board = checked(lemo/'styles/whiteboard/demo/engine/wb.js',
                        '66c01b55e1b07c13bf0f2edaee00a7ae73510e9151c1364400d63a2e97789a85')
        lib = checked(lemo/'core/lib.js',
                      'f6aafa10a156d52b066a39b9445b4d23f3261b326042a92b95bdea4ba71bac24')
        (work/'wb.mjs').write_bytes(board.replace(b'/core/lib.js', b'./lib.mjs'))
        (work/'lib.mjs').write_bytes(lib)
        shutil.copy(BASE/'ink.mjs', work)
        return json.loads(subprocess.check_output(
            ['node','--permission','--allow-fs-read='+tmp,'ink.mjs'], cwd=tmp))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('episode')
    parser.add_argument('master', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--lemo', type=Path, default=Path('/opt/workspace/lemo-opuscar'))
    args = parser.parse_args()
    ref = args.master
    cfg, plan = load(args.episode, ref)
    assets = ink(args.lemo)
    drawings = {str(i): assets[kind] for i, (kind, _) in enumerate(cfg['beats'], 1)
                if kind in BOARD}
    from studio import render
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2))
    render(ref,args.output,plan,drawings,cfg)


if __name__ == '__main__':
    main()
