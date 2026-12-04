# Individual microphone tests

One firmware per microphone. Each one uses the same driver as the [combined application](../combined_application), so a
microphone that passes here works there.

| Folder | Microphone | Wiring |
|---|---|---|
| [`spc18p8lm4h`](spc18p8lm4h) | Syntiant SPC18P8LM4H, PDM | [diagram](../docs/wiring.md#one-microphone-spc18p8lm4h) |
| [`im69d128s`](im69d128s) | Infineon IM69D128S, PDM | [diagram](../docs/wiring.md#one-microphone-im69d128s) |
| [`inmp441`](inmp441) | TDK InvenSense INMP441 module, I2S | [diagram](../docs/wiring.md#one-microphone-inmp441-module) |

They need any ESP32-S3 board and ESP-IDF v6.1 or later 6.x. The pins are at the top of each `main/main.c`.
Both PDM tests use DATA on GPIO5. With all microphones on one board, the SPC18P8LM4H is on GPIO6: change `.data` to 6 to test it there.

## Step 1: is it wired correctly?

```bash
cd inmp441
idf.py -p /dev/ttyACM0 flash monitor
```

On Linux, `ls -l /dev/serial/by-id` shows which port is which. Use the port of the serial chip (on the Waveshare board
*USB Single Serial*), because live audio comes from there.

The board records 3 seconds and prints the number of samples, the range, the DC offset, the level and a result:

| LED | Result | Meaning |
|---|---|---|
| blue | | recording |
| green, 2 s | `PASS` | The signal looks like a working microphone |
| red, 2 s | `FAIL - flat line` | All samples are the same. The data wire is stuck, open or shorted, or the microphone has no power or clock |
| red, 2 s | `FAIL - stuck near full scale` | The data wire is held high or low |
| red | `FAIL - the I2S driver did not start` | A pin is not usable on this board, or is used twice |

After a `FAIL`, check the joints in this order: 3V3, ground, clock, data, select pin. Then press reset.

After the result, the serial port changes to 921600 baud for live audio, so the monitor shows unreadable characters from
then on if a program asks for audio. That is normal. Close the monitor with `Ctrl+]`.

## Step 2: does it hear?

A microphone with power and clock but a blocked sound hole still passes step 1. Only sound can show that:

```bash
pip install pyserial numpy
python ../mic_test.py
```

It asks for 5 quiet seconds, then 5 seconds of speech or clapping. The microphone passes if the sound is at least 10 dB
above the quiet room. Both recordings are saved as WAV files in `recordings/`, so you can also listen to them.

```
INMP441  -  mic-test, USB cable
  Please be quiet. Press Enter to record the empty room.
  quiet    level  -60.1 dBFS   loudest  -57.8 dBFS   peak   0.9 %   DC     -3   lost frames 0
  Now press Enter, then speak or clap near the microphone for 5 seconds.
  speech   level  -38.4 dBFS   loudest  -31.0 dBFS   peak  21.5 %   DC     -3   lost frames 0
  PASS     the sound was 29 dB above the quiet room (needed: 10 dB)
```

*(Example of the layout. Your numbers will differ.)*

| Option | Use |
|---|---|
| `--list` | show the microphones that are connected |
| `--mic INMP441` | test only this one |
| `--quick 10` | no questions: record 10 seconds and report. Useful in scripts, the exit code is 0 for OK |
| `--port COM7` | a board whose serial chip is not a CH343, such as the CP2102N on the ESP32-S3-DevKitC-1 |
| `--out folder` | where the WAV files go |

The same tool also tests every microphone of a board with the combined firmware.

## What is normal?

- **IM69D128S is quieter** than the other two, by about 11 dB according to the datasheets. It is made for very loud sound.
- **The INMP441 starts late.** It is silent for up to 85 ms after the clock starts. The test skips the first half second.
- **No lost frames.** Our boards lost none in 9 minutes. If you see losses, try another USB cable or a port without a hub.

## Going back

These tests replace the program on the board and its partition table, but not the settings or recordings saved by the
combined firmware. Flash the combined firmware again and the drive is back.
