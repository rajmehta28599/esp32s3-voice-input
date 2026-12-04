# Wiring

All diagrams are drawn by [`draw_diagrams.py`](draw_diagrams.py) for this project. The pin names and numbers of the
microphones come from their datasheets, linked at the end.

**Before you start:** unplug the board, use the **3V3** pin (never 5V), and keep the microphone wires short (10 cm or
less is a good start). A 2 MHz clock on long loose wires is a common source of noise.

## The board

![Pins used in this project](images/pinout-board.svg)

| Function | GPIO | Where to change it |
|---|---|---|
| PDM CLOCK, shared by both PDM microphones | 4 | individual test: `main/main.c`, combined firmware: `idf.py menuconfig` → *Voice board* |
| PDM DATA of the IM69D128S, and of either PDM microphone in its individual test | 5 | same |
| PDM DATA of the SPC18P8LM4H in the combined firmware | 6 | same |
| I2S SCK | 15 | same |
| I2S WS | 16 | same |
| I2S SD | 17 | same |
| RGB status LED | 38 | same. Early ESP32-S3-DevKitC-1 boards (v1.0) use **48** |

The Waveshare board has one USB-C connector. A hub chip behind it gives the PC two devices over the same cable: a serial
port (CH343 chip) for flashing and live audio, and the ESP32-S3's own USB, which becomes the USB drive. On boards with two
USB connectors, the serial port is the one marked **UART** and the drive appears on the one marked **USB**.

GPIO35, 36 and 37 are used inside the module by the 8 MB PSRAM. Do not connect anything to them.

## Three microphones on one board

![Three microphones on one board](images/wiring-three-mics.svg)

This is the default of the combined firmware.

| ESP32-S3 | IM69D128S | SPC18P8LM4H | INMP441 module |
|---|---|---|---|
| 3V3 | 1 VDD | 1 Vdd | VDD |
| GND | 4 LR, 5 GND | 2 SELECT, 3 GROUND | L/R, GND |
| GPIO4 | 2 CLOCK | 4 CLOCK | |
| GPIO5 | 3 DATA | | |
| GPIO6 | | 5 DATA | |
| GPIO15 | | | SCK |
| GPIO16 | | | WS |
| GPIO17 | | | SD |

- The ESP32-S3 has two I2S units and only the first can receive PDM. It reads several data lines with one clock, so both PDM
  microphones share GPIO4 and each has its own data wire. The INMP441 uses the second unit.
- **The SPC18P8LM4H moves from GPIO5 to GPIO6** compared with its individual test. Never connect both data wires to GPIO5: with
  both select pins on ground, the microphones would work against each other.
- The clock wire now feeds two microphones. Keep both branches short.
- A microphone that is not fitted is reported as a fault, and the others work. Switch it off in `idf.py menuconfig` →
  *Voice board*.

After the first start, check that the names are right: scratch gently next to one microphone and watch its level bar in the
application.

## One microphone: SPC18P8LM4H

![SPC18P8LM4H wiring](images/wiring-spc18p8lm4h.svg)

| Pin | Name | Connect to | Note |
|---:|---|---|---|
| 1 | Vdd | 3V3 | 1.65 to 3.6 V. 0.1 µF to ground, close to the pin |
| 2 | SELECT | GND | ground = left channel |
| 3 | GROUND | GND | the ring around the sound hole |
| 4 | CLOCK | GPIO4 | 2.048 MHz here, normal mode is 1.1 to 4.8 MHz |
| 5 | DATA | GPIO5 | PDM |

## One microphone: IM69D128S

![IM69D128S wiring](images/wiring-im69d128s.svg)

| Pin | Name | Connect to | Note |
|---:|---|---|---|
| 1 | VDD | 3V3 | 1.62 to 3.6 V. 1 µF to ground, close to the pin |
| 2 | CLOCK | GPIO4 | 2.048 MHz here, normal mode is 1.2 to 3.3 MHz |
| 3 | DATA | GPIO5 | PDM |
| 4 | LR select | GND | ground = left channel |
| 5 | GND | GND | |

## One microphone: INMP441 module

![INMP441 wiring](images/wiring-inmp441.svg)

| Pin | Connect to | Note |
|---|---|---|
| VDD | 3V3 | 1.62 to 3.63 V |
| SCK | GPIO15 | 1.024 MHz here: the microphone needs 64 clocks per sample |
| WS | GPIO16 | 16 kHz |
| SD | GPIO17 | 24-bit I2S. The datasheet asks for a 100 kΩ resistor from SD to ground; check whether your module has one |
| L/R | GND | ground = left channel |
| GND | GND | |

If you use the bare chip instead of a module, also connect CHIPEN to 3V3 and add 0.1 µF between VDD and ground.

## Datasheets

- Syntiant SPC18P8LM4H-1, revision B-1: from [Syntiant](https://www.syntiant.com/) or its distributors
- [Infineon IM69D128S](https://www.infineon.com/part/IM69D128S)
- [TDK InvenSense INMP441](https://www.invensense.tdk.com/en-us/products/digital/inmp441)
- [ESP32-S3-DevKitC-1 user guide](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/index.html)
