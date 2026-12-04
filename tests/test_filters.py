import numpy as np
import pytest

from filters import NAMES, SR, live_filter

t = np.arange(4 * SR) / SR


@pytest.mark.parametrize("name", NAMES)
def test_same_length_for_any_chunk_size(name):
    x = np.random.default_rng(0).normal(0, 0.01, 10000).astype(np.float32)
    whole = live_filter(name).process(x)
    f = live_filter(name)
    parts = np.concatenate([f.process(x[i:i + 333]) for i in range(0, len(x), 333)])
    assert len(whole) == len(parts) == len(x) and np.allclose(whole, parts, atol=1e-5)


def test_band_removes_rumble_and_keeps_speech():
    def gain(freq):
        return np.std(live_filter("band").process(np.sin(2 * np.pi * freq * t).astype(np.float32))[SR:]) / np.sqrt(0.5)
    assert gain(30) < 0.12 and 0.95 < gain(1000) < 1.05


def test_noise_reduction_lowers_steady_noise():
    x = np.random.default_rng(0).normal(0, 0.01, len(t)).astype(np.float32)
    assert 20 * np.log10(np.std(live_filter("denoise").process(x)[2 * SR:]) / 0.01) < -8
