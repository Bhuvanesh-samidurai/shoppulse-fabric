"""Original soft background track, synthesised here so there is no licence to clear. 96 bpm, 8 bars = 20 s."""
import wave
from pathlib import Path

import numpy as np

SR, BAR = 44100, 2.5
BEAT = BAR / 4
CHORDS = [(48, [60, 64, 67, 71]), (45, [57, 60, 64, 67]), (41, [57, 60, 64, 65]), (43, [59, 62, 67, 69])]


def hz(note):
    return 440 * 2 ** ((note - 69) / 12)


def tone(note, length, attack, release, harmonics=(1, .25, .08)):
    t = np.arange(int(length * SR)) / SR
    wave_ = sum(a * np.sin(2 * np.pi * hz(note) * (i + 1) * t) for i, a in enumerate(harmonics))
    return wave_ * np.minimum(1, t / attack) * np.minimum(1, (length - t) / release)


def make():
    left, right = np.zeros(int(20 * SR)), np.zeros(int(20 * SR))

    def add(sound, at, gain, pan=0.5):
        a = int(at * SR)
        sound = sound[: len(left) - a] * gain
        left[a:a + len(sound)] += sound * (1 - pan)
        right[a:a + len(sound)] += sound * pan

    for bar in range(8):
        root, chord = CHORDS[bar % 4]
        start = bar * BAR
        for i, note in enumerate(chord):                      # warm pad
            add(tone(note, BAR + .4, .6, .8), start, .07, .3 + .13 * i)
        add(tone(root, BAR, .05, .6, (1, .2)), start, .16)    # soft bass
        for step in range(8):                                 # plucked arpeggio
            note = chord[[0, 1, 2, 3, 2, 1, 2, 3][step]] + 12
            t = np.arange(int(.6 * SR)) / SR
            add(tone(note, .6, .005, .1, (1, .15)) * np.exp(-t * 7), start + step * BEAT / 2, .11, .35 if step % 2 else .65)
        if bar >= 2:                                          # light pulse once the pages start
            t = np.arange(int(.25 * SR)) / SR
            kick = np.sin(2 * np.pi * (48 * t + 30 * (1 - np.exp(-t * 30)) / 30)) * np.exp(-t * 16)
            for beat in (0, 2):
                add(kick, start + beat * BEAT, .22)

    stereo = np.stack([left, right], axis=1)
    fade = np.ones(len(left))
    fade[:int(.3 * SR)] = np.linspace(0, 1, int(.3 * SR))
    fade[-int(2 * SR):] = np.linspace(1, 0, int(2 * SR))
    stereo *= fade[:, None] * (0.5 / np.abs(stereo).max())     # peak -6 dB: mild

    path = Path(__file__).resolve().parent / "music.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(SR)
        out.writeframes((stereo * 32767).astype("<i2").tobytes())
    return path


if __name__ == "__main__":
    print(make())
