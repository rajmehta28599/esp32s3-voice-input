# Live audio format

The same format is used over the USB cable and over Wi-Fi, by the individual tests and by the combined firmware.
Implementation: [`components/mic_board/live.c`](../components/mic_board/live.c) on the board,
[`board_link.py`](../combined_application/app/board_link.py) on the PC.

| Link | Settings |
|---|---|
| USB cable | The board's serial port, 8N1, **921600 baud**, or **2,000,000 baud** if the board has three microphones. The PC sends `?` at one speed and then the other until the board answers. At start-up it is the normal 115200 baud log; the board changes the speed when live audio is ready. |
| Wi-Fi | TCP port **8083** at `<board name>.local`. One listener at a time. Combined firmware only. |

## Commands from the PC

Every command is one byte, without a line ending.

| Byte | Meaning |
|---|---|
| `?` | Describe the board. The answer is one line of text, see below. |
| `1`, `2`, `3` | Select the microphone. Ignored if that microphone did not start. |
| `A` | Select all microphones of the board. Their frames alternate. |
| `S` | Cable only: start streaming. Repeat it every second; the board stops 5 seconds after the last `S`. |
| `X` | Cable only: stop streaming now. |

Over Wi-Fi, streaming starts when the PC connects and ends when it disconnects.

The answer to `?`:

```
#BOARD {"name":"voice-board-2","mics":[{"name":"IM69D128S","ok":true},{"name":"INMP441","ok":true}],"wifi":false}
```

`ok` is the result of the wiring check after power-up. `false` means that the signal was flat or stuck.

## Audio frames

Each frame carries 20 ms of one microphone. All numbers are little-endian.

| Offset | Type | Field | Value |
|---:|---|---|---|
| 0 | 4 bytes | magic | `MICF` |
| 4 | uint8 | format version | `1` |
| 5 | uint8 | microphone | `1`, `2`, `3` |
| 6 | uint16 | sequence number | +1 per frame of this microphone, wraps after 65535 |
| 8 | uint16 | samples per second | `16000` |
| 10 | uint16 | number of samples *n* | `320` |
| 12 | int16 × *n* | audio | mono PCM |

A frame is 652 bytes, so a stream needs 32.6 kB/s. That is 326 kbit/s on the cable. Two microphones use about 70 % of
921600 baud. Three need 978 kbit/s, which does not fit, and use about half of 2,000,000 baud.

A receiver should:

- search for `MICF`, check the version and the sample count, and go on searching if they are wrong. Log text from the
  start-up can be in front of the first frame;
- take the length from the header instead of looking for the next `MICF`, because audio can contain those bytes by chance;
- count gaps in the sequence number to measure lost frames;
- drop frames of another microphone for a moment after switching.

There is no checksum. USB and TCP protect the data on the way to the PC, and the sequence number shows any loss between
the ESP32-S3 and the USB chip.

## Security

The link has **no encryption and no login**. Anybody on the same network can listen to a board that is connected to
Wi-Fi. Use it only on a network you trust, or leave Wi-Fi unconfigured and use the cable.
