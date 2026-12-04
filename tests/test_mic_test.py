"""The fault detection of the individual microphone test."""
import numpy as np
from mic_test import SR, fault, loudest, dbfs

rng = np.random.default_rng(1)
room = rng.normal(0, 30 / 32768, 5 * SR)


def test_quiet_room_is_not_a_fault():
    assert fault(room, 5) is None


def test_wiring_faults_are_found():
    assert "flat line" in fault(np.full(5 * SR, -30935 / 32768), 5)         # stuck data line
    assert "flat line" in fault(np.zeros(5 * SR), 5)
    assert "full scale" in fault(np.where(rng.random(5 * SR) > 0.5, 1, -1) * 0.999, 5)
    assert "arrived" in fault(room[:SR], 5)


def test_one_clap_is_enough():
    x = room.copy()
    x[2 * SR:2 * SR + SR // 4] += rng.normal(0, 0.02, SR // 4)
    assert loudest(x) - dbfs(room) > 20 and loudest(room) - dbfs(room) < 1
