# Security

## Report a vulnerability

Use [private vulnerability reporting](https://github.com/rajmehta28599/esp32s3-voice-input/security/advisories/new) on
GitHub. Please do not open a public issue. Only the latest version on `main` is maintained.

## Known limits

These are properties of the current design, not new findings:

- The live audio link has no encryption and no login. Anybody on the same network can listen to a board that uses Wi-Fi.
- The Wi-Fi password is stored unencrypted in the flash of the ESP32-S3. Secure boot and flash encryption are not set up.
- The Sarvam API key is stored as text in a file that only your user account can read.

Use the USB cable, or a network you trust. See also [Privacy and security](README.md#privacy-and-security).
