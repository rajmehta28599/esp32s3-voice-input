/* WS2812 status LED on the RMT peripheral. SPDX-License-Identifier: MIT */
#include "driver/rmt_encoder.h"
#include "driver/rmt_tx.h"
#include "esp_rom_sys.h"
#include "mic_board.h"

#define LED_LEVEL 40                        /* 0..255 */

static rmt_channel_handle_t s_ch;
static rmt_encoder_handle_t s_enc;

esp_err_t led_init(int gpio)
{
    rmt_tx_channel_config_t tc = {
        .gpio_num = gpio,
        .clk_src = RMT_CLK_SRC_DEFAULT,
        .resolution_hz = 10 * 1000 * 1000,  /* 0.1 us per tick */
        .mem_block_symbols = 64,
        .trans_queue_depth = 4,
    };
    rmt_bytes_encoder_config_t ec = {
        .bit0 = { .duration0 = 4, .level0 = 1, .duration1 = 8, .level1 = 0 },
        .bit1 = { .duration0 = 8, .level0 = 1, .duration1 = 4, .level1 = 0 },
        .flags.msb_first = 1,
    };
    rmt_channel_handle_t ch;
    esp_err_t err = rmt_new_tx_channel(&tc, &ch);
    if (err != ESP_OK) return err;
    if ((err = rmt_new_bytes_encoder(&ec, &s_enc)) != ESP_OK) return err;
    if ((err = rmt_enable(ch)) != ESP_OK) return err;
    s_ch = ch;
    led_set(0, 0, 0);
    return ESP_OK;
}

void led_set(uint8_t r, uint8_t g, uint8_t b)
{
    if (!s_ch) return;
    uint8_t px[3] = { g, r, b };            /* the WS2812 expects green first */
    rmt_transmit_config_t tc = { .loop_count = 0 };
    if (rmt_transmit(s_ch, s_enc, px, sizeof(px), &tc) == ESP_OK) rmt_tx_wait_all_done(s_ch, 200);
    esp_rom_delay_us(100);                  /* latch */
}

void led_mic(int index)
{
    bool many = index == MIC_MAX;
    led_set(many || index == 2 ? LED_LEVEL : 0, index >= 1 ? LED_LEVEL : 0, many || index == 0 ? LED_LEVEL : 0);
}
