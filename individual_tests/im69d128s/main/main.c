/*
 * IM69D128S microphone test (Infineon, PDM).
 *
 *   Mic pin      ESP32-S3
 *   1 VDD        3V3      (1 uF to GND, close to the mic)
 *   2 CLOCK      GPIO4
 *   3 DATA       GPIO5
 *   4 LR select  GND      (left channel)
 *   5 GND        GND
 *
 * This microphone is 11 dB less sensitive than the other two by design (-37 dBFS instead of -26 dBFS at
 * 94 dB SPL), so lower numbers in the test are normal.
 *
 * SPDX-License-Identifier: MIT
 */
#include "mic_board.h"

#define LED_GPIO 38                         /* WS2812 on the board. Early ESP32-S3-DevKitC-1 boards use 48. */

void app_main(void)
{
    mic_t mic = { .name = "IM69D128S", .bus = MIC_PDM, .clk = 4, .data = 5 };
    mic_test_run(&mic, LED_GPIO);
}
