/*
 * INMP441 microphone test (TDK InvenSense, I2S).
 *
 *   Module pin   ESP32-S3
 *   VDD          3V3
 *   GND          GND
 *   SCK          GPIO15
 *   WS           GPIO16
 *   SD           GPIO17
 *   L/R          GND      (left channel)
 *
 * SPDX-License-Identifier: MIT
 */
#include "mic_board.h"

#define LED_GPIO 38                         /* WS2812 on the board. Early ESP32-S3-DevKitC-1 boards use 48. */

void app_main(void)
{
    mic_t mic = { .name = "INMP441", .bus = MIC_I2S, .clk = 15, .ws = 16, .data = 17 };
    mic_test_run(&mic, LED_GPIO);
}
