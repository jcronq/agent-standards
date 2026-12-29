"""Draws the picture of a preview: a spectrogram with the melody on it. Standard library only.

Every picture has the same axes and colours, so that voices can be compared at a glance.
"""
from __future__ import annotations

import cmath
import io
import math
import struct
import wave
import zlib

WIDTH, HEIGHT = 640, 224
SECONDS = 8  # left to right
LOW, OCTAVES = 60, 7  # bottom to top, 60 to 7680 Hz, every octave equally high
QUIET, LOUD = -90, -30  # dB below the loudest tone the file can hold; dark to bright
VOICE = 65, 500  # Hz, where the melody is looked for
SHADES = 48
#: dark to bright, then: line of the grid, melody, edge of the melody, no sound any more
STOPS = [(8, 8, 24), (52, 16, 92), (140, 32, 112), (222, 74, 74), (252, 160, 64), (255, 240, 176)]
GRID, MELODY, EDGE, NOTHING = SHADES, SHADES + 1, SHADES + 2, SHADES + 3
OTHERS = [(92, 92, 116), (96, 240, 255), (0, 24, 48), (30, 30, 36)]


def _palette() -> bytes:
    out = []
    for i in range(SHADES):
        at = i / (SHADES - 1) * (len(STOPS) - 1)
        k = min(int(at), len(STOPS) - 2)
        out.append(tuple(round(a + (b - a) * (at - k)) for a, b in zip(STOPS[k], STOPS[k + 1])))
    return bytes(c for colour in out + OTHERS for c in colour)


def _fft(x: list[complex], turn: dict[int, list[complex]]) -> list[complex]:
    n = len(x)
    if n == 1:
        return x
    if n not in turn:
        turn[n] = [cmath.exp(-2j * math.pi * k / n) for k in range(n // 2)]
    even = _fft(x[::2], turn)
    odd = [a * b for a, b in zip(turn[n], _fft(x[1::2], turn))]
    return [a + b for a, b in zip(even, odd)] + [a - b for a, b in zip(even, odd)]


def _samples(wav: bytes) -> tuple[list[float], int]:
    with wave.open(io.BytesIO(wav)) as w:
        width, rate = w.getsampwidth(), w.getframerate()
        data = w.readframes(SECONDS * rate)
    top = 1 << (8 * width - 1)
    return [int.from_bytes(data[i:i + width], "little", signed=True) / top for i in range(0, len(data), width)], rate


def analyse(wav: bytes) -> tuple[list[list[float]], list[float]]:
    """Per column of the picture: loudness in dB of every row, and the pitch in Hz, 0 for none."""
    x, rate = _samples(wav)
    n = 1 << round(math.log2(rate * .043))  # samples in one look, about 43 ms
    size = 2 * n
    window = [.5 - .5 * math.cos(2 * math.pi * (i + .5) / n) for i in range(n)]
    turn: dict[int, list[complex]] = {}
    pad = [0j] * n

    def powers(a: list[float], b: list[float]) -> tuple[list[float], list[float]]:
        # Two real signals in one go, as the real and the imaginary part
        z = _fft([complex(p, q) for p, q in zip(a, b)] + pad, turn)
        back = [z[-k].conjugate() for k in range(size)]
        return [abs(p + q) ** 2 / 4 for p, q in zip(z, back)], [abs(p - q) ** 2 / 4 for p, q in zip(z, back)]

    def echoes(a: list[float], b: list[float]) -> tuple[list[float], list[float]]:
        z = _fft([complex(p, q) for p, q in zip(a, b)], turn)  # how alike the sound is to itself, shifted
        return [c.real for c in z[:n]], [c.imag for c in z[:n]]

    shape = echoes(*powers(window, window))[0]
    full = (sum(window) / 2) ** 2
    lags = range(int(rate / VOICE[1]), min(int(rate / VOICE[0]) + 1, n - 1))
    # Value k of the transform stands for the stretch from k - 0.5 to k + 0.5
    edges = [LOW * 2 ** (OCTAVES * r / HEIGHT) * size / rate + .5 for r in range(HEIGHT + 1)]
    columns = min(WIDTH, math.ceil(len(x) / rate * WIDTH / SECONDS))
    half = [0.0] * (n // 2)
    x = half + x + [0.0] * (n + size)
    looks = []
    for c in range(columns + columns % 2):
        start = round(c * SECONDS / WIDTH * rate)
        looks.append([a * b for a, b in zip(x[start:start + n], window)])
    loud: list[list[float]] = []
    pitch: list[float] = []
    for i in range(0, len(looks), 2):
        two = powers(looks[i], looks[i + 1])
        for power, echo in zip(two, echoes(*two)):
            total = [0.0]
            for p in power[:n + 1]:
                total.append(total[-1] + p)

            def upto(at: float) -> float:
                k = min(int(at), n)
                return total[k] + (at - k) * (total[k + 1] - total[k])

            loud.append([10 * math.log10(max((upto(min(b, n)) - upto(min(a, n))) / max(b - a, 1e-9) / full, 1e-12))
                         for a, b in zip(edges, edges[1:])])
            pitch.append(_pitch(echo, shape, lags, rate))
    return loud[:columns], _steady(pitch[:columns])


def _pitch(echo: list[float], shape: list[float], lags: range, rate: int) -> float:
    if echo[0] / shape[0] < 1e-5:  # as good as silence
        return 0
    alike = {k: echo[k] / echo[0] * shape[0] / shape[k] for k in range(lags[0] - 1, lags[-1] + 2)}
    peaks = [k for k in lags if alike[k - 1] < alike[k] >= alike[k + 1]]
    # A sound that repeats after k also repeats after 2k: the shorter one is meant
    best = max(peaks, key=lambda k: alike[k] - .03 * math.log2(k), default=0)
    return rate / best if best and alike[best] > .6 else 0


def _steady(pitch: list[float]) -> list[float]:
    """Without single leaps: what is far from its neighbours is no melody."""
    out = []
    for i, p in enumerate(pitch):
        near = sorted(q for q in pitch[max(0, i - 4):i + 5] if q)
        out.append(p if p and len(near) >= 5 and abs(math.log2(p / near[len(near) // 2])) < .25 else 0)
    return out


def draw(wav: bytes) -> bytes:
    """A PNG of a PCM WAV file."""
    loud, pitch = analyse(wav)
    rows = [bytearray([NOTHING]) * WIDTH for _ in range(HEIGHT)]
    for c, column in enumerate(loud):
        for r, db in enumerate(column):
            rows[HEIGHT - 1 - r][c] = round(min(max((db - QUIET) / (LOUD - QUIET), 0), 1) * (SHADES - 1))

    def row(hz: float) -> int:
        return HEIGHT - 1 - int(math.log2(hz / LOW) / OCTAVES * HEIGHT)

    for hz in (100, 1000):
        for c in range(0, WIDTH, 4):
            rows[row(hz)][c] = GRID
    for second in range(1, SECONDS):
        for r in range(0, HEIGHT, 4):
            rows[r][second * WIDTH // SECONDS] = GRID
    for colour, thick in ((EDGE, 3), (MELODY, 1)):
        for c, hz in enumerate(pitch):
            for r in range(row(hz) - thick, row(hz) + thick + 1) if hz else ():
                rows[min(max(r, 0), HEIGHT - 1)][c] = colour

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 3, 0, 0, 0))
            + chunk(b"PLTE", _palette()) + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + bytes(r) for r in rows), 9))
            + chunk(b"IEND", b""))
