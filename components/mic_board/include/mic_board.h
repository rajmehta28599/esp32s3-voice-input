/*
 * mic_board: microphone drivers, status LED and live audio link shared by every firmware in this repository.
 * The individual tests and the combined application use exactly this code, so a microphone that passes its
 * test behaves the same in the application.
 *
 * SPDX-License-Identifier: MIT
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "driver/i2s_common.h"
#include "esp_err.h"

#define MIC_SAMPLE_RATE    16000
#define MIC_FRAME_SAMPLES  320              /* 20 ms */
#define MIC_MAX            3                /* per board: two PDM microphones on one clock and one I2S microphone */

/* ---------- Microphones ---------- */
typedef enum {
    MIC_PDM,                                /* SPC18P8LM4H, IM69D128S: CLOCK + DATA, select pin to GND */
    MIC_I2S,                                /* INMP441: SCK + WS + SD, L/R pin to GND */
} mic_bus_t;

typedef struct mic {
    const char *name;
    mic_bus_t bus;
    int clk;                                /* PDM CLOCK or I2S SCK */
    int data;                               /* PDM DATA  or I2S SD */
    int ws;                                 /* I2S WS, not used for PDM */
    i2s_chan_handle_t rx;                   /* set by mic_open(), NULL if that failed */
    bool alive;                             /* set by the caller after mic_check() */
    /* used by mic.c for two PDM microphones that share one clock and one I2S unit */
    struct mic *pair;
    int slot;                               /* position of this microphone in the pair, 0 or 1 */
    size_t n_kept;
    int16_t kept[MIC_FRAME_SAMPLES];        /* arrived while the other one was read */
} mic_t;

/* Opens n microphones and sets rx of those that work. Returns the first error. At most one I2S and two PDM microphones,
 * and the two PDM microphones must have the same clk and different data pins. Do not move or copy them afterwards. */
esp_err_t mic_open(mic_t *mics, int n);

/* Reads up to n samples as 16-bit mono at 16 kHz and returns how many arrived. Call it from one task only. */
size_t mic_read(mic_t *m, int16_t *out, size_t n, uint32_t timeout_ms);

typedef struct {
    int min, max;
    double mean, rms;                       /* rms without the DC offset */
    double pinned;                          /* share of samples at full scale, 0..1 */
    const char *fault;                      /* NULL when the signal looks like a working microphone */
} mic_health_t;

/* Finds wiring faults: a stuck or missing data line never looks like room noise. Returns true if healthy. */
bool mic_check(const int16_t *pcm, size_t n, mic_health_t *h);

/* ---------- WS2812 status LED ---------- */
esp_err_t led_init(int gpio);
void led_set(uint8_t r, uint8_t g, uint8_t b);
void led_mic(int index);                    /* 0 = blue, 1 = green, 2 = yellow, MIC_MAX = white (several), -1 = off */

/* ---------- Live audio (format: docs/protocol.md) ---------- */
typedef struct {
    const char *board;                      /* name the board reports to the PC */
    mic_t *mics;
    int count;
    bool (*wifi_up)(void);                  /* optional */
} live_config_t;

/* Three microphones do not fit into 921600 baud. The PC tries both speeds. */
#define LIVE_BAUD(count)   ((count) > 2 ? 2000000 : 921600)

/* Takes over UART0 at LIVE_BAUD(cfg->count) and answers the PC from then on. Log output stops. cfg is copied. */
void live_start(const live_config_t *cfg);

/* Hands over a connected TCP client. Returns false if another client is already listening. */
bool live_attach(int sock);

/* ---------- Individual microphone test ---------- */
/* Checks one microphone, prints PASS or FAIL on the serial monitor (115200 baud), then starts live audio. */
void mic_test_run(mic_t *m, int led_gpio);
