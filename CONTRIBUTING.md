# Contributing

Bug reports, test results from other boards or microphones, and pull requests are welcome.

## Report a problem

[Open an issue](https://github.com/rajmehta28599/esp32s3-voice-input/issues/new/choose) and include the board, the
microphone, the ESP-IDF or Python version, and the output. For a microphone fault, run its
[individual test](individual_tests/README.md) first and paste the `RESULT` line.

Do not attach recordings of people without their consent, and remove API keys and Wi-Fi passwords from logs.
Report security problems as described in [SECURITY.md](SECURITY.md), not in a public issue.

## Change the code

```bash
pip install pytest pyflakes -r combined_application/app/requirements.txt
python -m pyflakes combined_application/app benchmark individual_tests docs tests
python -m pytest tests
```

For firmware changes, build every project you touched. GitHub Actions compiles all of them for each pull request.

- Keep a pull request to one subject and say how you tested it: on which hardware, or only compiled.
- Add a test when you change how text is understood, how audio is received or how a result is scored.
- If you change the live audio format, update [docs/protocol.md](docs/protocol.md), the firmware and `board_link.py` together.
- The diagrams are generated. Edit [`docs/draw_diagrams.py`](docs/draw_diagrams.py), not the SVG files.
- Do not commit recordings, keys, saved orders or build folders. `.gitignore` covers the usual ones.

Contributions are published under the [MIT License](LICENSE).
