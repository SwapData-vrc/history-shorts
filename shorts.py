# usage: python shorts.py topics/<slug>.json  -> out/<slug>.mp4 + .txt
import sys, time
from engine.render import render

if __name__ == '__main__':
    if len(sys.argv) < 2: sys.exit(__doc__ or 'usage: python shorts.py topics/<slug>.json')
    t = time.time()
    for p in sys.argv[1:]:
        print('->', render(p), f'({time.time() - t:.0f}s)')
