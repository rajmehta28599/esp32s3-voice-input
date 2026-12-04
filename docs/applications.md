# Scope, applications and use cases

This project turns speech near an ESP32-S3 board into text on a PC, and shows how well each microphone does it. What happens
with the text is up to your application. Food ordering is included as a finished example, not as the purpose.

## Scope

| Included | Not included |
|---|---|
| Firmware for three digital microphones, with a wiring check | Speech recognition on the ESP32-S3 itself |
| Live audio from one or more boards, over USB cable or Wi-Fi | Encryption and login on the audio link |
| Finding each spoken sentence, without a button or wake word | Wake words, recognising who is speaking |
| Offline English speech to text; Hindi and Gujarati with a Sarvam AI key | Other languages, translation |
| Recording to a USB drive | Battery operation, housing, certification |
| Test and comparison of microphones | Calibrated sound level measurement |
| One example with a conversation and spoken replies: ordering | Ready-made connections to other systems |

## What the parts can be used as

| Use | How | State |
|---|---|---|
| **Speech to text** | Window: *Transcribe*. Command line: `--listen` | Ready |
| **Text for another program** | `--listen --log` adds every sentence to `~/voice-input/heard.jsonl`, or use the code below | Ready |
| **Voice commands** | Match the text with your own words and start an action | Add your words and actions |
| **Conversation with spoken replies** | Replace `menu.json`, `nlu.py` and `dialog.py` | Ordering is the example |
| **Microphone evaluation** | Window: *Compare mics*, and [`benchmark/`](../benchmark) | Ready |
| **Audio recorder** | Record after power-up to the USB drive, or `--record file.wav` | Ready |

## Applications by field

| Level | Meaning |
|---|---|
| **A** | The parts are here. Add your own words and actions |
| **B** | Also needs another model or service, for example for sounds, speakers or translation |
| **C** | Also needs other hardware or a different firmware |

Ordering, speech to text and microphone comparison are included. The other entries are ideas for your own application.

| Field | Application | Level |
|---|---|:---:|
| **Home and buildings** | Lights, fans, air conditioning, curtains, appliances | A |
| | Lift, door and meeting-room control without touching | A |
| | Intercom and visitor registration | A |
| **Offices** | Meeting notes and dictation | A |
| | Who said what in a meeting | B |
| | Live captions and translation | B |
| **Factories and warehouses** | Hands-free picking, counting and quality checks | A |
| | Maintenance reports and checklists by voice | A |
| | Machine fault detection from sound | B |
| **Health and care** | Dictated notes, voice forms, nurse call by voice | A |
| | Help call for elderly people: "help me" | A |
| | Cough, snoring or fall sound detection | B |
| **Education** | Reading practice, spoken quizzes, lecture notes | A |
| | Pronunciation scoring | B |
| **Accessibility** | Computer or device control for people who cannot use their hands | A |
| | Captions for people who are hard of hearing | A |
| **Shops and restaurants** | Table, counter, kiosk and drive-through orders (*the example here*) | A |
| | Calling a waiter, stock counting, price lookup, spoken feedback | A |
| **Hotels, travel, public places** | Room service and reception requests, information kiosks, tickets | A |
| | Interpreter at a counter | B |
| **Banks and service desks** | Queue and form filling by voice | A |
| | Recognising a person by voice | B |
| **Farming** | Field notes, pump and irrigation commands | A |
| | Animal and insect sounds | B |
| **Security** | Glass break, alarm, scream or gunshot detection | B |
| | Direction of a sound | C |
| **Vehicles and robots** | Voice commands for robots, carts and machines | A |
| | In-car assistant | C |
| **Toys and wearables** | Talking toys, badge or pocket recorders | C |
| **Audio engineering** | Comparing microphones, housings and positions (*included*) | A |
| | Noise level logging in relative dB, collecting recordings to train a model | A |
| | Calibrated sound level meter | C |

## Use cases in detail

| Use case | Spoken | What the application does | To add |
|---|---|---|---|
| Room control | "Turn on the meeting room light" | Switches a relay or calls the building system | Words for rooms and devices, the connection |
| Warehouse picking | "Shelf twelve, five boxes" | Books the quantity and reads it back | Number and shelf rules, the stock system |
| Maintenance report | "Pump three is leaking" | Saves time, machine and text, opens a ticket | Machine names, the ticket system |
| Dictated notes | Free speech | Writes the text to a file | Nothing: `--listen --log` |
| Reading practice | A sentence shown on the screen | Marks it right or wrong | Your sentences in `test_sentences.txt`. The test also gives the recogniser the words of `menu.json` as hints, so replace those too |
| Ordering | "Two roti with butter" | Asks, confirms, saves the order | Nothing: included |

## Start your own application

Save this as `my_commands.py` in `combined_application/app/` and run `python my_commands.py --listen`. It calls your function
for every sentence, with all options of `voice_input.py`:

```python
import voice_input
from assistant import Assistant

COMMANDS = {("light", "on"): "LIGHT ON", ("light", "off"): "LIGHT OFF"}


def on_sentence(event):
    words = event["heard"].lower().replace(".", "").replace(",", "").split()
    for needed, action in COMMANDS.items():
        if all(w in words for w in needed):
            print("ACTION:", action)            # switch a relay, send a message, call your system
            return
    print("no command:", event["heard"])


Assistant.emit = staticmethod(on_sentence)
voice_input.main()
```

## Before you choose a use

- **A PC does the recognition.** The board records and sends. Recognition on the ESP32-S3 itself is limited to small sets of
  commands and needs a different firmware.
- **Recognition makes mistakes**, above all in noise. Do not use it alone for medicine, emergencies, payments, door locks or
  moving machines. Add a confirmation and another way to operate the device.
- **The audio link is not encrypted**, and always-on listening records people. Tell them, ask for consent where needed, and
  check the law for health, banking, school and workplace use.
