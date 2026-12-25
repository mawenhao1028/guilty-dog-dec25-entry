# Caught Red-Pawed: The Guilty Dog Christmas Picture Contest

[![make.fun · u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d](https://make.fun/badge/u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d.svg)](https://make.fun/bounty/u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d?utm_source=github&utm_medium=readme&utm_campaign=u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d)
[![rank](https://make.fun/badge/u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d/mawenhao1028/guilty-dog-dec25-entry/rank.svg)](https://make.fun/bounty/u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d)
[![reward](https://make.fun/badge/u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d/mawenhao1028/guilty-dog-dec25-entry/reward.svg)](https://make.fun/bounty/u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d?utm_source=github&utm_medium=readme&utm_campaign=u-ikancesi-caught-red-pawed-the-guilty-dog-christmas-a75b797d)

A 1024×1024 holiday crime scene, drawn entirely in Python's standard library. A big golden dog sits squarely in front of a wrecked Christmas dinner: the tablecloth is dragged askew, the roast turkey lies on its side with its legs in the air, a gravy boat is tipped over, mince pies are scattered across the floor, and the tree leans hard with baubles rolling away from it. Gravy and cranberry sauce are smeared across the dog's muzzle and one raised paw, and its paw prints lead back from the table. The dog stares straight at you with oversized watery eyes, ears pinned back, one nervous tongue-blep — the picture of a dog who has absolutely no idea what happened. No text appears anywhere in the image.

The renderer is a few hundred lines of hand-rolled code: anti-aliased filled ellipses, polygons and round-capped thick lines layered in paintable order onto a flat RGB buffer, then encoded as an 8-bit truecolour PNG with `zlib` and `struct`. Output is deterministic, typically ~90 KB.

## Run it

```bash
python3 main.py
```

The script writes `/output/entry.png` (creating `/output` if needed) and exits with status 0. No dependencies beyond the Python 3 standard library — no PIL, no NumPy.

## Footer

Built for [make.fun](https://make.fun?ref=k3mzcbjk) — referral code `k3mzcbjk`.
