/*
 * SPC18P8LM4H microphone test (Syntiant, PDM).
 *
 *   Mic pin      ESP32-S3
 *   1 Vdd        3V3      (0.1 uF to GND, close to the mic)
 *   2 SELECT     GND      (left channel)
 *   3 GROUND     GND
 *   4 CLOCK      GPIO4
 *   5 DATA       GPIO5
 *
 * SPDX-License-Identifier: MIT
 */
#include "mic_board.h"

#define LED_GPIO 38                         /* WS2812 on the board. Early ESP32-S3-DevKitC-1 boards use 48. */

void app_main(void)
{
    mic_t mic = { .name = "SPC18P8LM4H", .bus = MIC_PDM, .clk = 4, .data = 5 };
    mic_test_run(&mic, LED_GPIO);
}
