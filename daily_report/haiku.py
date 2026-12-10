"""一句の音の数を数えて、五七五になっているかを見る。

モデルに、一句と一緒に読みをひらがなで書かせ、その読みの音（モーラ）を数える。
小さい「ゃゅょぁぃぅぇぉゎ」は前の字と合わせて 1 音、「っ」「ん」「ー」は 1 音と数える。
"""

from __future__ import annotations

import re

SMALL = set("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")
SPLIT = re.compile(r"[\s　/／・、。]+")


def morae(kana: str) -> int:
    n = 0
    for ch in kana:
        if ch in SMALL:
            continue
        if "ぁ" <= ch <= "ゖ" or "ァ" <= ch <= "ヺ" or ch == "ー":
            n += 1
    return n


def check(reading: str) -> tuple[bool, list[int]]:
    """読み（句ごとに空白か「/」で区切る）が 5・7・5 か。字余りは認めない。"""
    parts = [p for p in SPLIT.split(reading.strip()) if p]
    counts = [morae(p) for p in parts]
    return counts == [5, 7, 5], counts
