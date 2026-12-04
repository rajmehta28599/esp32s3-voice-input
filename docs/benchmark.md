# Benchmark

Two tests: one with the real microphones and a loudspeaker, one with the software alone.

## 1. Microphones with real sound

A loudspeaker played the same 141-second recording for each microphone: silence, a 200 to 7000 Hz sweep, 15 spoken
orders, then the same 15 orders with artificial kitchen noise (8 dB below the voice). Every microphone was recorded
twice, in opposite order. The recordings went through the application's own listener and offline recogniser (Whisper
*medium*, English). Measured on 3 December 2026 in an occupied room.

![Orders understood exactly](images/benchmark.svg)

| Microphone | Condition | Exact | Wrong | Missed | Asked first | Reply to noise | Speech above noise |
|---|---|---:|---:|---:|---:|---:|---:|
| INMP441 | room noise | **24/30** | 3 | 3 | 0 | 1 | 6.8 dB |
| INMP441 | room + kitchen noise | **16/30** | 10 | 4 | 3 | 0 | 1.4 dB |
| IM69D128S | room noise | **20/30** | 5 | 5 | 4 | 0 | -0.1 dB |
| IM69D128S | room + kitchen noise | **16/30** | 7 | 7 | 5 | 0 | 3.9 dB |
| SPC18P8LM4H | both | not scored | | | | | |

- **Exact:** item, quantity and choice were all right.
- **Missed:** no sentence was caught, usually because it ran into the next one.
- **Asked first:** the system would ask "Did you say ...?" before accepting. These are also counted as exact or wrong.

**The SPC18P8LM4H has no score.** The data line of the test sample was stuck during the session, which is a wiring fault
and says nothing about the microphone. It had streamed normally earlier.

| Microphone | Samples per second | Frames received | Frames lost | Room noise | Test sweep | Datasheet sensitivity |
|---|---:|---:|---:|---:|---:|---:|
| INMP441 | 16003 | 14210 | 0 | -59.9 dBFS | -44.3 dBFS | -26 dBFS |
| IM69D128S | 16004 | 14201 | 0 | -67.6 dBFS | -58.2 dBFS | -37 dBFS |

The IM69D128S records quieter by design, to cope with very loud sound. That is not a fault. The rate is measured with the
PC's clock and includes a small timing error of the test itself.

### Do the filters help?

| Filter | INMP441, room | INMP441, kitchen | IM69D128S, room | IM69D128S, kitchen |
|---|---:|---:|---:|---:|
| Off | 24/30 | 16/30 | 20/30 | 16/30 |
| Speech band | 21/30 | 15/30 | 19/30 | 15/30 |
| Noise reduction | 23/30 | 16/30 | 19/30 | 16/30 |

No. The filters make live listening more pleasant for people, but no filter improved the recognition of orders.

### What these numbers do not say

- The voice was computer-generated and came from a loudspeaker. Real people, accents and distances will score differently.
- 30 orders per cell is little: a gap of 4 or 5 orders can be chance. The same microphone and condition gave 12 of 15 in
  one pass and 4 of 15 in the other.
- The distances between loudspeaker and microphones were not measured, and they affect every score.
- The recordings were made with the firmware as it was before this repository was prepared. The microphone driver
  settings are the same; the frame header on the cable was different. The scoring is the code in this repository.
- **None of these scores is good enough for real customers yet.**

## 2. Software alone

`noise_test.py` needs no hardware. It puts the 15 orders into one unbroken noisy stream and lets the always-on listener
find them.

| Noise | Voice above noise | Exact | Wrong | Missed | False triggers | Sentence complete after |
|---|---:|---:|---:|---:|---:|---:|
| none | clean | 15/15 | 0 | 0 | 0 | 0.6 s |
| kitchen | 10 dB | 14/15 | 1 | 0 | 0 | 0.7 s |
| kitchen | 5 dB | 7/15 | 1 | 7 | 0 | 0.4 s |
| other voices | 20 dB | 14/15 | 1 | 0 | 0 | 0.6 s |
| other voices | 10 dB | 11/15 | 4 | 0 | 0 | 0.6 s |
| other voices | 5 dB | 1/15 | 6 | 8 | 0 | 0.4 s |

There were no false triggers in this test. It works well while the customer is clearly louder than the rest. At 10 dB over
other voices it starts to fail, and at 5 dB it is not usable. A microphone close to the customer should help more
than any filter.

## Repeat it

```bash
pip install -r combined_application/app/requirements.txt
python -m piper.download_voices --download-dir ~/piper_voices en_US-ljspeech-medium en_US-amy-medium

python benchmark/noise_test.py                # no hardware

python benchmark/mic_benchmark.py record      # boards in front of the loudspeaker, about 5 minutes per microphone
python benchmark/mic_benchmark.py analyse     # prints the tables
python docs/draw_diagrams.py                  # draws the chart again
```

Raw results: [`mic_benchmark.json`](../benchmark/results/mic_benchmark.json),
[`noise_test.json`](../benchmark/results/noise_test.json). The sound recordings are not published, because they contain
background sound of the room.
