# ESP32-S3 Voice Input

[![Checks](https://github.com/rajmehta28599/esp32s3-voice-input/actions/workflows/checks.yml/badge.svg)](https://github.com/rajmehta28599/esp32s3-voice-input/actions/workflows/checks.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![ESP-IDF 6.1+](https://img.shields.io/badge/ESP--IDF-6.1%2B-red.svg)](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32s3/)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](combined_application/README.md#pc-application)

**Up to three digital MEMS microphones on one ESP32-S3, live audio to the PC, and offline speech to text.**

The firmware reads the SPC18P8LM4H, IM69D128S and INMP441 at the same time and streams them over USB or Wi-Fi. The PC
application turns speech into text for commands, notes, forms, kiosks and spoken conversations, and shows which microphone is
understood best.

Built on the [ESP32-S3](https://www.espressif.com/en/products/socs/esp32-s3) and
[ESP-IDF](https://github.com/espressif/esp-idf) by **Espressif Systems** ([@espressif](https://github.com/espressif)).

**Contents:** [Scope and use cases](#scope-and-use-cases) · [Parts](#what-is-in-this-repository) · [Hardware](#hardware) ·
[Quick start](#quick-start) · [Features](#features) · [Results](#results) ·
[Privacy](#privacy-and-security) · [Contributing](#contributing) ·
[License](#license)

![Speech to text in the application window](docs/images/speech-to-text.png)

*Speech to text from three microphones at the same time, with the [simulated board](#try-it-without-hardware) and a computer voice.*

## Scope and use cases

| Ready to use | Add your own words and actions | Needs other models or hardware |
|---|---|---|
| Speech to text, live | Voice control of rooms, devices and machines | Wake word, recognising the speaker |
| Recording to a USB drive | Hands-free reports, checklists, stock counting | Sound detection: alarms, machine faults |
| Microphone test and comparison | Kiosks, reception, service desks | Translation |
| Ordering, as a finished example | Education, care and accessibility tools | Battery devices, recognition on the chip |

The full list by field, the limits, and a short program to start your own application:
**[Scope, applications and use cases](docs/applications.md)**.

### Example: ordering

One complete application is included. It understands spoken food orders, asks for missing choices and answers aloud:

> **Customer:** Two roti, please.
> **System:** Two roti. Would you like butter, oil or plain?
> **Customer:** With butter.
> **System:** I have two roti with butter. Is that all?

![The ordering example](docs/images/example-ordering.png)

## What is in this repository

| Part | What it does |
|---|---|
| [`individual_tests/`](individual_tests) | One small firmware per microphone and a PC tool. They answer two questions: is it wired correctly, and does it hear? |
| [`combined_application/`](combined_application) | The firmware for one, two or three microphones on one board, and the PC application with window and command line |
| [`components/mic_board/`](components/mic_board) | Microphone drivers, wiring check, status LED and live audio link. Tests and application use the same code |
| [`benchmark/`](benchmark) | Repeatable comparison of microphones and noise conditions, with results |
| [`docs/`](docs) | [Wiring](docs/wiring.md), [live audio format](docs/protocol.md), [benchmark](docs/benchmark.md), [scope and use cases](docs/applications.md) |

```mermaid
flowchart LR
    M["Microphone<br/>PDM or I2S"] --> B["ESP32-S3<br/>record, check, stream"]
    B -- "USB drive" --> W["WAV files<br/>STATUS.TXT"]
    B -- "USB cable or Wi-Fi<br/>16 kHz audio" --> L["PC: listener<br/>finds each sentence"]
    L --> R["Recognition<br/>Whisper offline<br/>or Sarvam cloud"]
    R --> D["Your application<br/>commands, notes, forms"]
    R --> S["Example: ordering<br/>asks, confirms, replies"]
```

## Hardware

| | Interface | Sensitivity | Signal to noise | Pins on the ESP32-S3 |
|---|---|---|---|---|
| **SPC18P8LM4H** (Syntiant) | PDM | -26 dBFS | 65 dB(A) | CLOCK 4, DATA 6 (alone: DATA 5) |
| **IM69D128S** (Infineon) | PDM | -37 dBFS | 69 dB(A) | CLOCK 4, DATA 5 |
| **INMP441** (TDK InvenSense) | I2S | -26 dBFS | 61 dB(A) | SCK 15, WS 16, SD 17 |

Typical datasheet values. The board is a Waveshare **ESP32-S3-DEV-KIT-N16R8** (16 MB flash, 8 MB PSRAM). The individual
tests run on any ESP32-S3 board. The combined firmware needs 16 MB flash and 8 MB octal PSRAM.

![Pins used in this project](docs/images/pinout-board.svg)

![Three microphones on one board](docs/images/wiring-three-mics.svg)

The diagram for each microphone, pin tables and notes are in **[docs/wiring.md](docs/wiring.md)**.

## Quick start

### 1. Get the code and ESP-IDF

```bash
git clone https://github.com/rajmehta28599/esp32s3-voice-input.git
cd esp32s3-voice-input
```

Install [ESP-IDF v6.1](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32s3/get-started/index.html) or later 6.x
and open a terminal in which `idf.py` works.

### 2. Test one microphone

Wire it as shown in [docs/wiring.md](docs/wiring.md), then flash its test and read the result:

```bash
cd individual_tests/inmp441                  # or im69d128s, spc18p8lm4h
idf.py -p /dev/ttyACM0 flash monitor         # Windows: -p COM5
```

```
================ INMP441 test ================
I2S: SCK GPIO15, WS GPIO16, SD GPIO17, L/R pin to GND
Recording 3 seconds...
  ...
RESULT: PASS - the signal looks like a working microphone
```

Close the monitor (`Ctrl+]`) and check that the microphone really hears:

```bash
cd ../..                                     # back to the main folder
pip install pyserial numpy
python individual_tests/mic_test.py
```

More in **[individual_tests/README.md](individual_tests/README.md)**, including what each fault message means.

### 3. Run the combined application

```bash
cd combined_application/firmware
idf.py -p /dev/ttyACM0 flash                 # all three microphones. Other combinations: idf.py menuconfig

cd ../app
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt                          # with an NVIDIA GPU: requirements-gpu.txt
python -m piper.download_voices --download-dir ~/piper_voices en_US-ljspeech-medium
python voice_input_ui.py
```

Pick the microphone, choose *Transcribe* and press **Start**. *Assistant* runs the ordering example. The first start
downloads the Whisper model (about 1.5 GB). More in **[combined_application/README.md](combined_application/README.md)**.

### Try it without hardware

Install the application as above, then let a simulated board "speak" your own recordings:

```bash
python simulate_board.py my_speech.wav       # first terminal. --mics 3 simulates three microphones
python voice_input_ui.py --wifi localhost    # second terminal
```

## Features

**Board**
- Checks every microphone after power-up and names the fault: a flat line, or a data wire stuck high or low
- Up to three microphones on one board: two PDM microphones share one clock, the INMP441 uses the second I2S unit
- Records 30 seconds from all microphones at the same time and shows the files as a **USB drive**, with no software on the PC
- Sets its clock from Wi-Fi or from a file copied to the drive, and never overwrites a recording
- Streams live over the USB cable or Wi-Fi. The LED is on whenever audio is being sent: blue for microphone 1,
  green for 2, yellow for 3, white for all together

**PC application**
- Uses one microphone, or **all of them at the same time**: it compares what each one heard and gives one reply
- **Compare mics:** you read a sentence aloud, and each microphone is marked correct, wrong or not heard. Saved for a spreadsheet
- A *Mic on / Mic off* button: when it is off, the boards send nothing and their LEDs are dark
- Always listening, without a button or a wake word
- Shows what was heard, plays the microphone live, and warns when a microphone sends no signal
- Offline in English, or with a Sarvam AI key in English, Hindi and Gujarati
- Every sentence can be passed to [your own program](docs/applications.md#start-your-own-application)

**Ordering example**
- Asks for missing choices and unclear quantities, and stays silent for anything that is not an order
- Listens twice, with and without hints from the menu. If the results disagree it asks "Did you say ...?" instead of guessing
- The menu is one file: [`menu.json`](combined_application/app/menu.json)

## Results

15 spoken sentences (food orders) from a loudspeaker, each microphone recorded twice, offline English recognition:

![Orders understood exactly](docs/images/benchmark.svg)

No audio frame was lost in about 9 minutes of streaming. None of the filters improved recognition. Let the
user confirm important actions, as the ordering example does. Method, all numbers and limits: **[docs/benchmark.md](docs/benchmark.md)**.

## Privacy and security

- **Offline mode** sends nothing to the internet. **Cloud mode** sends the detected sentences to Sarvam AI, not the whole stream.
- Only confirmed orders are saved. The text of everything heard is kept only if you start with `--log`.
- The live audio link has **no encryption and no login**. Use Wi-Fi only on a network you trust.
- The Wi-Fi password is stored unencrypted in the flash of the ESP32-S3.
- Always-on listening records people. Tell them, and check the rules that apply where you use it.

## Contributing

```bash
pip install pytest -r combined_application/app/requirements.txt
python -m pytest tests                       # conversation, audio format, both links, filters, fault detection
```

GitHub Actions runs these tests and compiles all firmware variants for every change. See [CONTRIBUTING.md](CONTRIBUTING.md),
[SECURITY.md](SECURITY.md) and the [changelog](CHANGELOG.md).

## License

[MIT](LICENSE), copyright 2026 [Raj Mehta](https://github.com/rajmehta28599).

ESP32-S3, ESP-IDF and Espressif are names of Espressif Systems (Shanghai) Co., Ltd. The libraries keep their own licenses and are not part of this repository. Two matter if you distribute a finished
product: **piper-tts** is GPL-3.0-or-later, and **PySide6** is LGPL-3.0 or GPL. The English reply voice (LJ Speech) is in
the public domain. SPC18P8LM4H, IM69D128S, INMP441, ESP32 and all other product names belong to their owners; this is an
independent project.
