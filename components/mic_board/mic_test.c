/* Self-test for one microphone, used by the projects in individual_tests/. SPDX-License-Identifier: MIT */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mic_board.h"

#define TEST_SECONDS 3

void mic_test_run(mic_t *m, int led_gpio)
{
    static mic_t mic;                       /* live audio keeps using it after app_main() has returned */
    mic = *m;
    esp_err_t led = led_init(led_gpio);

    printf("\n================ %s test ================\n", mic.name);
    if (mic.bus == MIC_PDM) printf("PDM: CLOCK GPIO%d, DATA GPIO%d, select pin to GND\n", mic.clk, mic.data);
    else printf("I2S: SCK GPIO%d, WS GPIO%d, SD GPIO%d, L/R pin to GND\n", mic.clk, mic.ws, mic.data);
    if (led != ESP_OK) printf("Status LED on GPIO%d: %s (the test continues)\n", led_gpio, esp_err_to_name(led));

    esp_err_t err = mic_open(&mic, 1);
    if (err != ESP_OK) {
        printf("RESULT: FAIL - the I2S driver did not start: %s\n", esp_err_to_name(err));
        led_set(40, 0, 0);
        return;
    }

    size_t n = TEST_SECONDS * MIC_SAMPLE_RATE;
    int16_t *pcm = malloc(n * sizeof(int16_t));
    if (!pcm) {
        printf("RESULT: FAIL - not enough memory\n");
        return;
    }
    mic_read(&mic, pcm, MIC_SAMPLE_RATE / 2, 1000);         /* the microphone needs up to 85 ms to start */
    printf("Recording %d seconds...\n", TEST_SECONDS);
    led_mic(0);
    size_t got = mic_read(&mic, pcm, n, 1000);
    mic_health_t h;
    mic.alive = mic_check(pcm, got, &h);
    free(pcm);

    printf("  samples    %u of %u\n", (unsigned)got, (unsigned)n);
    printf("  range      %d to %d\n", h.min, h.max);
    printf("  DC offset  %.0f\n", h.mean);
    printf("  level      %.1f dBFS (rms %.0f)\n", 20 * log10(h.rms / 32768 + 1e-9), h.rms);
    if (mic.alive) printf("RESULT: PASS - the signal looks like a working microphone\n");
    else printf("RESULT: FAIL - %s\n", h.fault);
    led_set(mic.alive ? 0 : 40, mic.alive ? 40 : 0, 0);
    vTaskDelay(pdMS_TO_TICKS(2000));
    led_set(0, 0, 0);

    printf("Next: close this monitor and run  python individual_tests/mic_test.py  to check that it hears sound.\n");
    printf("The serial port now changes to %d baud for live audio.\n", LIVE_BAUD(1));
    live_config_t cfg = { .board = "mic-test", .mics = &mic, .count = 1 };
    live_start(&cfg);
}
