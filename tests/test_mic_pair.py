"""Compiles components/mic_board/mic.c for this PC with a simulated I2S driver: two PDM microphones share one I2S unit, and
the sound of one must never appear in the other."""
import shutil
import subprocess
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "components" / "mic_board"
STUB = r"""
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef int esp_err_t;
enum { ESP_OK = 0, ESP_FAIL = -1, GPIO_NUM_NC = -1, I2S_NUM_0 = 0, I2S_NUM_1 = 1, I2S_ROLE_MASTER = 0 };
typedef struct chan *i2s_chan_handle_t;
typedef struct { int id, dma_desc_num, dma_frame_num; } i2s_chan_config_t;
#define I2S_CHANNEL_DEFAULT_CONFIG(i, role) { .id = (i) }
enum { I2S_DATA_BIT_WIDTH_16BIT, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO, I2S_SLOT_MODE_STEREO, I2S_PDM_DSR_16S };
enum { I2S_PDM_SLOT_LEFT = 2, I2S_PDM_RX_LINE0_SLOT_LEFT = 2, I2S_PDM_RX_LINE1_SLOT_LEFT = 8 };
typedef struct { struct { int dn_sample_mode; } clk_cfg; struct { int slot_mode, slot_mask; } slot_cfg; struct { int clk, dins[4]; } gpio_cfg; } i2s_pdm_rx_config_t;
typedef struct { struct { int rate; } clk_cfg; struct { int slot_mode; } slot_cfg; struct { int mclk, bclk, ws, dout, din; } gpio_cfg; } i2s_std_config_t;
#define I2S_PDM_RX_CLK_DEFAULT_CONFIG(r) { 0 }
#define I2S_PDM_RX_SLOT_PCM_FMT_DEFAULT_CONFIG(w, m) { .slot_mode = (m) }
#define I2S_STD_CLK_DEFAULT_CONFIG(r) { (r) }
#define I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(w, m) { (m) }
esp_err_t i2s_new_channel(const i2s_chan_config_t *, void *, i2s_chan_handle_t *);
esp_err_t i2s_channel_init_pdm_rx_mode(i2s_chan_handle_t, const i2s_pdm_rx_config_t *);
esp_err_t i2s_channel_init_std_mode(i2s_chan_handle_t, const i2s_std_config_t *);
esp_err_t i2s_channel_enable(i2s_chan_handle_t);
esp_err_t i2s_del_channel(i2s_chan_handle_t);
esp_err_t i2s_channel_read(i2s_chan_handle_t, void *, size_t, size_t *, uint32_t);
"""
MAIN = r"""
#include <assert.h>
#include <stdio.h>
#include "mic_board.h"
/* Microphone on data pin p delivers p * 1000 + t % 1000, where t counts its samples. */
struct chan { int id, pdm, n, din[2], t, limit; } ch[2];
int opened;
esp_err_t i2s_new_channel(const i2s_chan_config_t *c, void *tx, i2s_chan_handle_t *rx) { ch[c->id].id = c->id; ch[c->id].limit = 1 << 30; *rx = &ch[c->id]; opened++; return ESP_OK; }
esp_err_t i2s_channel_init_pdm_rx_mode(i2s_chan_handle_t h, const i2s_pdm_rx_config_t *c)
{
    assert(h->id == 0);                                     /* only the first unit can receive PDM */
    h->pdm = 1; h->n = __builtin_popcount(c->slot_cfg.slot_mask);
    h->din[0] = c->gpio_cfg.dins[0]; h->din[1] = c->gpio_cfg.dins[1];
    assert((h->n == 2) == (c->slot_cfg.slot_mode == I2S_SLOT_MODE_STEREO));
    return ESP_OK;
}
esp_err_t i2s_channel_init_std_mode(i2s_chan_handle_t h, const i2s_std_config_t *c) { assert(h->id == 1); h->n = 2; h->din[0] = h->din[1] = c->gpio_cfg.din; return ESP_OK; }
esp_err_t i2s_channel_enable(i2s_chan_handle_t h) { return ESP_OK; }
esp_err_t i2s_del_channel(i2s_chan_handle_t h) { return ESP_OK; }
esp_err_t i2s_channel_read(i2s_chan_handle_t h, void *out, size_t size, size_t *got, uint32_t ms)
{
    size_t unit = h->n * (h->pdm ? 2 : 4), want = size / unit, k = want;
    if ((int)k > h->limit - h->t) k = h->limit - h->t;
    for (size_t i = 0; i < k; i++, h->t++) for (int s = 0; s < h->n; s++) {
        int v = h->din[s] * 1000 + h->t % 1000;
        if (h->pdm) ((int16_t *)out)[h->n * i + s] = v; else ((int32_t *)out)[h->n * i + s] = v * 65536;
    }
    *got = k * unit;
    return k == want ? ESP_OK : ESP_FAIL;
}
static void check(mic_t *m, int *next, size_t n, size_t expect)
{
    static int16_t b[4096];
    size_t k = mic_read(m, b, n, 0);
    assert(k == expect);
    for (size_t i = 0; i < k; i++) {
        assert(b[i] / 1000 == m->data);
        if (*next < 0) *next = b[i] % 1000;
        assert(b[i] % 1000 == (*next)++ % 1000);
    }
}
int main(void)
{
    static mic_t m[3] = { { .name = "a", .bus = MIC_PDM, .clk = 4, .data = 5 }, { .name = "i", .bus = MIC_I2S, .clk = 15, .ws = 16, .data = 17 },
                          { .name = "s", .bus = MIC_PDM, .clk = 4, .data = 6 } };
    assert(mic_open(m, 3) == ESP_OK && opened == 2 && m[0].rx == m[2].rx && m[1].rx != m[0].rx);
    int next[3] = { 0, 0, 0 };
    for (int r = 0; r < 100; r++) for (int i = 0; i < 3; i++) check(&m[i], &next[i], 320, 320);    /* all in turn: nothing lost */
    for (int r = 0; r < 50; r++) check(&m[0], &next[0], 320, 320);      /* only one: the other one forgets its old sound */
    next[2] = -1;
    check(&m[2], &next[2], 700, 700);                                   /* other block sizes */
    next[0] = -1;
    check(&m[0], &next[0], 123, 123);
    ch[0].limit = ch[0].t + 100;                                        /* the driver runs dry in the middle */
    size_t have = m[0].n_kept;
    check(&m[0], &next[0], 320, have + 100 < 320 ? have + 100 : 320);
    static mic_t one = { .name = "s", .bus = MIC_PDM, .clk = 4, .data = 5 };
    ch[0] = (struct chan){ 0 };
    assert(mic_open(&one, 1) == ESP_OK && !one.pair);
    int n = 0;
    check(&one, &n, 1000, 1000);
    puts("ok");
    return 0;
}
"""


@pytest.mark.skipif(not shutil.which("gcc"), reason="needs gcc")
def test_two_pdm_microphones_are_never_mixed_up(tmp_path):
    (tmp_path / "driver").mkdir()
    (tmp_path / "stub.h").write_text(STUB)
    for f in ("driver/i2s_common.h", "driver/i2s_pdm.h", "driver/i2s_std.h", "esp_err.h"):
        (tmp_path / f).write_text('#include "stub.h"\n')
    (tmp_path / "main.c").write_text(MAIN)
    exe = tmp_path / "mic_pair"
    subprocess.run(["gcc", "-std=gnu17", "-fsanitize=address,undefined", "-I", tmp_path, "-I", SOURCE / "include", tmp_path / "main.c",
                    SOURCE / "mic.c", "-lm", "-o", exe], check=True)
    assert subprocess.run([exe], capture_output=True, text=True, check=True).stdout == "ok\n"
