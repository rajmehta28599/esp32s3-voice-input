# Combined application

`firmware/` runs on the board. `app/` runs on the PC. Speech to text and the microphone test work for any subject. The
conversation and the menu are an example; [start your own application](../docs/applications.md#start-your-own-application).

## Firmware

It needs an ESP32-S3 with 16 MB flash and 8 MB octal PSRAM (N16R8) and ESP-IDF v6.1 or later 6.x.

### Build and flash

```bash
cd firmware
idf.py menuconfig                            # optional: Voice board -> name, microphones, pins
idf.py -p /dev/ttyACM0 flash monitor
```

| Setting | Default |
|---|---|
| Board name, also the Wi-Fi name `<name>.local` | `voice-board-1` |
| IM69D128S, INMP441, SPC18P8LM4H fitted | yes, all three on one board ([wiring](../docs/wiring.md#three-microphones-on-one-board)) |
| Seconds recorded after power-up | 30 |
| Local time, minutes ahead of UTC | 330 (India) |

Two smaller ready-made configurations, each with its own build folder:

```bash
idf.py -B build/one_mic  -D SDKCONFIG=build/one_mic/sdkconfig  -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.one_mic"  build    # SPC18P8LM4H, DATA on GPIO5
idf.py -B build/two_mics -D SDKCONFIG=build/two_mics/sdkconfig -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.two_mics" build    # IM69D128S + INMP441
```

Always flash through the serial chip's port. The other USB device of the board is the drive.

### What happens after power-up

1. The clock is set, if Wi-Fi or `SYNC.TXT` is there (up to 12 seconds if the network does not answer).
2. All microphones record 30 seconds at the same time. The LED is **white**, or **blue** if the board has only one.
3. Each recording is checked. A microphone with a wiring fault is reported and not saved.
4. A USB drive appears with the WAV files and `STATUS.TXT`. When it is full, the oldest recordings are deleted.
5. Live audio is ready, 1 to 2 minutes after power-up. The LED is on again whenever audio is being sent:
   **blue** for microphone 1, **green** for 2, **yellow** for 3, **white** for all together.

### Files on the drive

| File | Use |
|---|---|
| `VOICE_20261204_101500_IM69D128S.wav` | Recording: date, time, microphone. 16 kHz, 16-bit, mono. Without a clock the name has a counter instead: `VOICE_0007_...` |
| `STATUS.TXT` | Clock, Wi-Fi and the result for each microphone |
| `WIFI.TXT` | You create it. Line 1: Wi-Fi name. Line 2: password. Line 3, optional: UTC offset such as `+05:30`. Restart the board. It saves the settings in the chip and deletes the file. 2.4 GHz networks only |
| `SYNC.TXT` | You create it, with any content, if there is no Wi-Fi. Copy it to the drive and restart the board at once: its clock starts at the time of the copy |

## PC application

Python 3.10 or later. An NVIDIA GPU is optional. With one (RTX 4060 laptop), a sentence is recognised in 0.2 to 0.5
seconds. Without one it takes longer; try a smaller model with `--model small` on the command line.

```bash
cd app
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt                          # with an NVIDIA GPU on Linux: requirements-gpu.txt
python -m piper.download_voices --download-dir ~/piper_voices en_US-ljspeech-medium
```

### The window

```bash
python voice_input_ui.py
```

- **Input:** all microphones of all connected boards. A board that is still starting is shown below the list.
- **Transcribe** writes down what is heard, on any subject. **Assistant** runs the ordering example: it also takes the order
  and answers.
- **All microphones** listens to all of them at the same time: every microphone has its own listener. When you have spoken, the same moment is cut
  from all of them and recognised, and the version most of them agree on is used. One sentence gives one reply.
- **Compare mics:** see below.
- **Mic on / Mic off** switches the microphones off and on without stopping. While it is off, the boards send nothing and their LEDs
  are dark. The last sentence is still completed, so it takes 1.6 seconds.
- **Sound filter:** for your ears. In our tests, speech was recognised best with the filter off.
- **Monitor:** plays the microphone live. With several microphones, choose which one you hear. Use headphones. Next to a loudspeaker it would squeal, and then it switches itself off.
- **Transcript:** time, microphone, filter, language, what was heard, the reply. *Original* and *Filtered* play the sentence.

Stay quiet for the first 3 seconds after **Start**, while the room is measured.

### Compare mics

```bash
python voice_input_ui.py --test
```

The window shows a sentence. Read it aloud in one go, and wait for the next one. Nothing is ordered and nobody answers.

- A sentence with menu items is **correct** when item, quantity and choice are right. Other sentences need every word right.
- Talk that is not like the sentence is not counted. If you did say the sentence, press **I said it: count as not
  recognised**, otherwise the score looks better than it is.
- Results are saved in `~/voice-input/mic_tests/`, one file per test, for any spreadsheet program.
- Your own sentences go into [`app/test_sentences.txt`](app/test_sentences.txt), one per line.

For a fair comparison, put the microphones side by side, read at least 30 sentences, and use several speakers. The menu hints
given to the recogniser are the same for every microphone.

### The command line

```bash
python voice_input.py --listen               # speech to text, first microphone found
python voice_input.py                        # the ordering example, with replies
python voice_input.py --mic INMP441          # choose one
python voice_input.py --mic all              # all microphones at the same time
python voice_input.py --wav order.wav        # recordings instead of a board
python voice_input.py --help
```

### Options of both

| Option | Use |
|---|---|
| `--wifi 192.168.1.50` | a board at this address. `voice-board-1.local` and `voice-board-2.local` are always tried |
| `--port COM7` | a board whose serial chip is not a CH343 |
| `--engine offline` | never use the cloud, even if a key is saved |
| `--log` | also keep the text of everything heard, in `heard.jsonl` |
| `--mute` | do not play the replies |

Confirmed orders are added to `~/voice-input/orders.jsonl`, one line each. `VOICE_INPUT_DATA` changes the folder.

### Hindi and Gujarati

Offline recognition is English only: Whisper was not reliable for short Hindi orders and not usable for Gujarati in our
tests. The application therefore supports the [Sarvam AI](https://docs.sarvam.ai/) speech service:

```bash
python cloud.py --setup                      # paste your own API key once. It is checked and stays on this PC
python cloud.py --check                      # says and recognises one order in each language
```

The key is saved in `~/.config/voice-input/.env`, readable only by you. The service costs money per use.

### Your own menu (ordering example)

Edit [`app/menu.json`](app/menu.json):

```json
"lassi": {
  "say":      {"hi": "लस्सी", "gu": "લસ્સી"},
  "aliases":  ["lassi", "लस्सी", "લસ્સી"],
  "variants": {"sweet": ["sweet", "meethi", "मीठी", "મીઠી"], "salty": ["salty", "namkeen", "नमकीन", "ખારી"]},
  "ask_variant": true
}
```

`aliases` are all ways customers say the item. `variants` are the choices, and `ask_variant` makes the system ask for one
if the customer did not say it. New choices also need an entry in `variant_say`, which is how the system says them. Run
`python -m pytest tests` afterwards: it checks that every choice the system says is also understood. Tests that name items
you removed will fail and can be deleted.

### How the code is divided

| File | Task |
|---|---|
| `board_link.py` | finds boards, receives live audio over cable or Wi-Fi |
| `listener.py` | finds the sentences of the nearest speaker in the endless stream |
| `filters.py` | speech band and noise reduction for live listening |
| `offline_speech.py`, `cloud.py` | recognition and spoken replies |
| `mic_score.py` | marks and counts for the microphone test |
| `nlu.py` | finds items, quantities and choices in the text, in three languages |
| `dialog.py` | the conversation: asks, confirms, cancels |
| `assistant.py` | one sentence in, one reply out; saves orders |
| `audio_out.py` | sound output |
| `voice_input_ui.py`, `voice_input.py` | window and command line |
| `simulate_board.py` | a board without hardware |

## If something does not work

| Problem | Try this |
|---|---|
| No board found | Wait 2 minutes after power-up. Use a USB cable that carries data. `python board_link.py` shows what the PC sees. Another serial chip needs `--port` |
| Permission denied on Linux | `sudo usermod -aG dialout $USER`, then log out and in again |
| "In use by another program" | Close the serial monitor and other windows of the application |
| "This microphone sends no signal" | A wiring fault. Check the wires, then flash the [individual test](../individual_tests) |
| No LED | Early ESP32-S3-DevKitC-1 boards have it on GPIO48: `idf.py menuconfig` → *Voice board* |
| It answers too late or never | It waits for 0.7 seconds of silence. In a loud room it cannot find the end of the sentence: go closer to the microphone |
| It hears its own reply | It ignores the microphone while it speaks. Lower the volume if the room has a long echo |
| The drive does not appear | Wait until the recordings have finished. On boards with two USB connectors, use the one marked USB |
