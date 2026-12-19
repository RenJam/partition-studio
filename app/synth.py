"""Synthèse audio simple : Score → fichier WAV (timbre type violon/piano doux)."""
from __future__ import annotations

import wave

import numpy as np

from .score import Score

SAMPLE_RATE = 44100


def midi_to_freq(midi: int) -> float:
    return 440.0 * 2.0 ** ((midi - 69) / 12.0)


def _note_signal(freq: float, dur: float, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Onde d'une note : harmoniques + enveloppe attaque/décroissance/release."""
    n = max(int(dur * sr), 1)
    t = np.arange(n) / sr
    sig = np.zeros(n)
    # harmoniques (timbre riche mais doux)
    for h, amp in ((1, 1.0), (2, 0.45), (3, 0.25), (4, 0.12), (5, 0.06)):
        sig += amp * np.sin(2 * np.pi * freq * h * t)
    # léger vibrato
    sig *= 1.0 + 0.004 * np.sin(2 * np.pi * 5.5 * t)

    attack = max(int(0.012 * sr), 1)
    release = max(int(0.05 * sr), 1)
    env = np.ones(n)
    env[:attack] = np.linspace(0.0, 1.0, attack)
    env[-release:] *= np.linspace(1.0, 0.0, release)
    # décroissance naturelle
    env *= np.exp(-1.8 * t / max(dur, 0.05))
    return sig * env


def render_wav(score: Score, path: str, sr: int = SAMPLE_RATE) -> float:
    """Rend le score en WAV 16 bits. Retourne la durée en secondes."""
    sec_per_beat = 60.0 / max(1, score.tempo)
    total = score.total_beats() * sec_per_beat + 0.5
    n_total = int(total * sr)
    buffer = np.zeros(n_total, dtype=np.float64)

    for note in score.sorted_notes():
        start = int(note.start * sec_per_beat * sr)
        dur = note.duration * sec_per_beat
        sig = _note_signal(midi_to_freq(note.midi), dur, sr)
        end = min(start + len(sig), n_total)
        buffer[start:end] += sig[: end - start] * (note.velocity / 127.0)

    # normalisation
    peak = np.max(np.abs(buffer))
    if peak > 0:
        buffer = buffer / peak * 0.85

    pcm = (buffer * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return total