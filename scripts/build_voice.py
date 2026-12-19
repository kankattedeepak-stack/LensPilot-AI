"""Build the optional offline English voice clips. No network, no customer data.

From the project root run python scripts/build_voice.py on a machine with FFmpeg
built with Flite and libmp3lame. The prebuilt speaker files ship in web/assets.
Only fictional fixtures defined in this script are used. These are pronunciations
of individual values, not a second way to calculate or verify an offer.
"""
from __future__ import annotations

import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'web' / 'assets' / 'voice'
NUM = ('zero one two three four five six seven eight nine ten eleven twelve thirteen '
       'fourteen fifteen sixteen seventeen eighteen nineteen').split()
TENS = 'zero ten twenty thirty forty fifty sixty seventy eighty ninety'.split()
CITIES = dict(pune='Poo nay', bengaluru='Bengalooroo', mumbai='Mumbai', chennai='Chennai',
              delhi='Delhi', kolkata='Kolkata', hyderabad='Hyderabad')
BASIC = {
    'change-budget': 'If you increase your budget, here is the new offer.',
    'change-deadline': 'If you can wait longer, here is the new offer.',
    'change-review': 'Choose on screen to check a new quote. Your cart is still empty.',
    'empty': 'Your cart is empty.',
    'intro': 'What kind of glasses are you looking for?',
    'clarify': 'I need a little more information. Please check the question on screen.',
    'answer': 'I have put the answer in the chat.',
    'held': 'A temporary reservation was made. Check the cart timer for its current status.',
    'released': 'The pair was released.',
    'expired': 'This offer has expired. Please verify the pair again.',
    'error': 'I could not complete that request. Please check the message on screen.',
    'unknown': 'Please check the details on screen.',
    'quote': 'Check the quote on screen for the full price and delivery estimate.',
    'blue-cut': 'With blue cut lenses.',
    'breakdown': 'The price breakdown is shown in the chat.',
    'lens-0': 'No extra charge for lenses.',
    'lens-30000': 'Lenses, three hundred rupees.',
    'coating-40000': 'Blue cut coating, four hundred rupees.',
    'delivery-0': 'Free delivery.',
    'delivery-4900': 'Delivery, forty nine rupees.',
    'discount-10000': 'Savings, one hundred rupees.',
    'no_match': 'I could not find an exact match. Please review your requirements.',
    'no_match-budget': 'The full price is over your budget. Would you like to change your request?',
    'no_match-fit': 'I could not verify the fit. Please check the measurements.',
    'no_match-fit_or_style': 'I could not find a match for both the fit and the style.',
    'no_match-stock': 'The matching pair is unavailable or already reserved.',
    'no_match-lens': 'I could not verify the requested lenses for a matching frame.',
    'no_match-deadline': 'I could not find a matching pair that arrives in time.',
    'no_match-exact_date': 'I could not confirm delivery for that exact date.',
    'no_match-measurements': 'The frame details are incomplete. Please try another pair.',
    'no_match-availability': 'I could not verify stock and delivery for a matching pair.',
}


def cardinal(n):
    if not 0 <= n < 100_000:
        raise ValueError('Price outside this voice pack')
    if n < 20:
        return NUM[n]
    for divisor, word in ((1000, ' thousand'), (100, ' hundred'), (10, '')):
        if n >= divisor:
            head, tail = divmod(n, divisor)
            prefix = TENS[head] if divisor == 10 else cardinal(head) + word
            return prefix + (' ' + cardinal(tail) if tail else '')


def phrases():
    clips = BASIC.copy()
    amounts = set()
    # Small, synthetic stock demo + sample quote. Unsupported terms use a generic answer.
    for colour, shape in (('black','rectangle'), ('gunmetal','aviator')):
        clips[f'style-{colour}-{shape}'] = f'I found {colour} {shape} frames.'
    for price in (50_000, 62_000, 95_000):
        clips[f'frame-{price}'] = f'Frame, {cardinal(price // 100)} rupees.'
        saving = price // 10
        clips[f'discount-{saving}'] = f'Savings, {cardinal(saving // 100)} rupees.'
        for lens in (0, 30_000, 40_000, 70_000):
            for shipping in (0, 4900):
                for discount in (0, saving):
                    amounts.add(price + lens + shipping - discount)
    for total in sorted(amounts):
        # Never round a fractional amount to whole rupees.
        if total % 100 == 0 and 0 <= total < 10_000_000:
            clips[f'price-{total}'] = f'The total was {cardinal(total // 100)} rupees.'
    for key, name in CITIES.items():
        for n in range(1, 8):
            unit = 'day' if n == 1 else 'days'
            clips[f'route-{key}-{n}'] = f'Demo delivery to {name} in {cardinal(n)} {unit}.'
    return clips


def emit(item):
    key, phrase = item
    if not re.fullmatch('[a-z0-9_-]+', key):
        raise ValueError('Invalid clip key')
    with TemporaryDirectory() as work:
        Path(work, 'line.txt').write_text(phrase, encoding='ascii')
        trim = 'silenceremove=start_periods=1:start_duration=0.008:start_threshold=-58dB'
        audio = subprocess.run([
            'ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error',
            '-f', 'lavfi', '-i', 'flite=voice=slt:textfile=line.txt',
            '-af', f'{trim},areverse,{trim},areverse,loudnorm=I=-19:TP=-2.5:LRA=9,aresample=16000',
            '-ar', '16000', '-ac', '1', '-codec:a', 'libmp3lame', '-b:a', '32k',
            '-map_metadata', '-1', '-bitexact', '-f', 'mp3', '-'
        ], cwd=work, stdout=subprocess.PIPE, check=True).stdout
    if len(audio) < 600:
        raise ValueError(f'Empty clip {key}')
    (OUT / (key + '.mp3')).write_bytes(audio)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    clips = phrases()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(emit, clips.items()))
    (OUT / 'clips.json').write_text(json.dumps(sorted(clips), indent=1) + '\n', encoding='utf-8')
    print('Synthesized', len(clips), 'local English clips')


if __name__ == '__main__':
    main()
