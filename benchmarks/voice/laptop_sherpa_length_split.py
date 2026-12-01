"""Splits the clips of the sherpa-onnx laptop run (laptop_sherpa_worker_run.py) into those up to 18 s and those over 18 s.

Reads ~/rvt/sherpa_run/results.json (the text of every clip) and ~/rvt/fleurs_sherpa/manifest.csv with the WAV files, and prints the
word error of each group per language. Plain word edit distance on the raw reference text, not the harness normaliser, so the
figures differ a little from the table of that run. No new decoding.
"""
import json, os, wave, csv, pathlib
R = json.load(open(os.path.expanduser('~/rvt/sherpa_run/results.json'), encoding='utf-8'))
H = R['hypotheses']
root = pathlib.Path(os.path.expanduser('~/rvt/fleurs_sherpa'))
rows = list(csv.DictReader(open(root / 'manifest.csv', encoding='utf-8')))

def edit(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]

stats = {}
for r in rows:
    d = wave.open(str(root / r['path'])).getnframes() / 16000
    ref, hyp = r['reference'].split(), H.get(r['path'], '').split()
    grp = 'over18' if d > 18 else 'under18'
    for key in (r['language'], 'all'):
        s = stats.setdefault((key, grp), [0, 0, 0, 0.0])
        s[0] += 1; s[1] += edit(ref, hyp); s[2] += len(ref); s[3] += d
print('NOTE: raw reference text, plain word edit distance; not the harness normaliser')
for key in ('hi', 'ta', 'te', 'ml', 'kn', 'all'):
    for grp in ('under18', 'over18'):
        s = stats.get((key, grp))
        if s and s[2]:
            print('%-4s %-8s clips %3d  mean %.1f s  word error %.1f%%' % (key, grp, s[0], s[3] / s[0], 100 * s[1] / s[2]))
