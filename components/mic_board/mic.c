/* Microphone input (PDM and I2S) and the wiring check. SPDX-License-Identifier: MIT */
#include <math.h>
#include <string.h>
#include "driver/i2s_pdm.h"
#include "driver/i2s_std.h"
#include "mic_board.h"

/* m2: second PDM microphone on the same clock, or NULL */
static esp_err_t open_one(mic_t *m, mic_t *m2)
{
    /* only the first I2S unit can receive PDM, so leave it free for that */
    i2s_chan_config_t cc = I2S_CHANNEL_DEFAULT_CONFIG(m->bus == MIC_PDM ? I2S_NUM_0 : I2S_NUM_1, I2S_ROLE_MASTER);
    cc.dma_desc_num = 12;                                   /* 240 ms of buffer */
    cc.dma_frame_num = MIC_FRAME_SAMPLES;
    i2s_chan_handle_t rx;
    esp_err_t err = i2s_new_channel(&cc, NULL, &rx);
    if (err != ESP_OK) return err;

    if (m->bus == MIC_PDM) {
        i2s_pdm_rx_config_t pc = {
            .clk_cfg  = I2S_PDM_RX_CLK_DEFAULT_CONFIG(MIC_SAMPLE_RATE),
            .slot_cfg = I2S_PDM_RX_SLOT_PCM_FMT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
            .gpio_cfg = { .clk = m->clk, .dins = { m->data, m2 ? m2->data : GPIO_NUM_NC, GPIO_NUM_NC, GPIO_NUM_NC } },
        };
        pc.clk_cfg.dn_sample_mode = I2S_PDM_DSR_16S;        /* 2.048 MHz clock: normal mode of both PDM mics */
        pc.slot_cfg.slot_mask = I2S_PDM_SLOT_LEFT;          /* select pin to GND */
        if (m2) {                                           /* each has its own data line, samples arrive in turn */
            pc.slot_cfg.slot_mode = I2S_SLOT_MODE_STEREO;
            pc.slot_cfg.slot_mask = I2S_PDM_RX_LINE0_SLOT_LEFT | I2S_PDM_RX_LINE1_SLOT_LEFT;
        }
        err = i2s_channel_init_pdm_rx_mode(rx, &pc);
    } else {
        /* The INMP441 needs 64 clocks per frame, so both 32-bit slots are read and the left one is used. */
        i2s_std_config_t sc = {
            .clk_cfg  = I2S_STD_CLK_DEFAULT_CONFIG(MIC_SAMPLE_RATE),
            .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO),
            .gpio_cfg = { .mclk = GPIO_NUM_NC, .bclk = m->clk, .ws = m->ws, .dout = GPIO_NUM_NC, .din = m->data },
        };
        err = i2s_channel_init_std_mode(rx, &sc);
    }
    if (err == ESP_OK) err = i2s_channel_enable(rx);
    if (err != ESP_OK) {
        i2s_del_channel(rx);
        return err;
    }
    m->rx = rx;
    if (m2) {
        m2->rx = rx;
        m->pair = m2;
        m2->pair = m;
        m2->slot = 1;
    }
    return ESP_OK;
}

esp_err_t mic_open(mic_t *mics, int n)
{
    esp_err_t first = ESP_OK;
    for (int i = 0; i < n; i++) {
        mics[i].rx = NULL;
        mics[i].pair = NULL;
        mics[i].slot = 0;
        mics[i].n_kept = 0;
    }
    for (int i = 0; i < n; i++) {
        mic_t *m2 = NULL;
        if (mics[i].pair) continue;                         /* opened together with an earlier one */
        for (int k = i + 1; k < n && mics[i].bus == MIC_PDM && !m2; k++) {
            if (mics[k].bus == MIC_PDM && mics[k].clk == mics[i].clk) m2 = &mics[k];
        }
        esp_err_t err = open_one(&mics[i], m2);
        if (first == ESP_OK) first = err;
    }
    return first;
}

/* Reads one of two microphones that share an I2S unit and keeps what arrived for the other one, up to 20 ms. */
static esp_err_t read_pair(mic_t *m, int16_t *out, size_t want, size_t *got, uint32_t timeout_ms)
{
    static int16_t both[2 * MIC_FRAME_SAMPLES];
    if (m->n_kept) {
        *got = want < m->n_kept ? want : m->n_kept;
        memcpy(out, m->kept, *got * sizeof(int16_t));
        m->n_kept -= *got;
        memmove(m->kept, m->kept + *got, m->n_kept * sizeof(int16_t));
        return ESP_OK;
    }
    size_t bytes = 0;
    esp_err_t e = i2s_channel_read(m->rx, both, want * 2 * sizeof(int16_t), &bytes, timeout_ms);
    size_t k = bytes / (2 * sizeof(int16_t));
    mic_t *o = m->pair;
    if (o->n_kept + k > MIC_FRAME_SAMPLES) {                /* nobody reads the other one: forget its oldest sound */
        size_t drop = o->n_kept + k - MIC_FRAME_SAMPLES;
        o->n_kept -= drop;
        memmove(o->kept, o->kept + drop, o->n_kept * sizeof(int16_t));
    }
    for (size_t i = 0; i < k; i++) {
        out[i] = both[2 * i + m->slot];
        o->kept[o->n_kept++] = both[2 * i + o->slot];
    }
    *got = k;
    return e;
}

size_t mic_read(mic_t *m, int16_t *out, size_t n, uint32_t timeout_ms)
{
    static int32_t pair[2 * MIC_FRAME_SAMPLES];             /* left, right */
    size_t got = 0;
    while (m->rx && got < n) {
        size_t want = n - got, bytes = 0, k = 0;
        esp_err_t e;
        if (want > MIC_FRAME_SAMPLES) want = MIC_FRAME_SAMPLES;
        if (m->pair) {
            e = read_pair(m, out + got, want, &k, timeout_ms);
        } else if (m->bus == MIC_PDM) {
            e = i2s_channel_read(m->rx, out + got, want * sizeof(int16_t), &bytes, timeout_ms);
            k = bytes / sizeof(int16_t);
        } else {
            e = i2s_channel_read(m->rx, pair, want * 2 * sizeof(int32_t), &bytes, timeout_ms);
            k = bytes / (2 * sizeof(int32_t));
            for (size_t i = 0; i < k; i++) out[got + i] = (int16_t)(pair[2 * i] >> 16);
        }
        got += k;
        if (e != ESP_OK) break;
    }
    return got;
}

bool mic_check(const int16_t *pcm, size_t n, mic_health_t *h)
{
    *h = (mic_health_t){ 0 };
    if (n == 0) {
        h->fault = "no samples arrived: the I2S driver delivered nothing";
        return false;
    }
    int mn = INT16_MAX, mx = INT16_MIN;
    size_t rail = 0;
    double sum = 0, sum2 = 0;
    for (size_t i = 0; i < n; i++) {
        int v = pcm[i];
        sum += v;
        sum2 += (double)v * v;
        if (v < mn) mn = v;
        if (v > mx) mx = v;
        if (v >= 32000 || v <= -32000) rail++;
    }
    h->min = mn;
    h->max = mx;
    h->mean = sum / n;
    h->rms = sqrt(fmax(0, sum2 / n - h->mean * h->mean));
    h->pinned = (double)rail / n;
    if (mx - mn < 16) {
        h->fault = "flat line: the data wire is stuck, open or shorted, or the mic has no power or clock";
    } else if (h->pinned > 0.30 || fabs(h->mean) > 24000) {
        h->fault = "stuck near full scale: the data wire is held high or low";
    }
    return h->fault == NULL;
}
