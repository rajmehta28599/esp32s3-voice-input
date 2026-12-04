/*
 * Live audio over UART0 and, if the application offers it, one TCP client. The format is described in
 * docs/protocol.md. The LED is on whenever audio is being sent: blue for microphone 1, green for 2, yellow for 3,
 * white for all microphones together.
 *
 * SPDX-License-Identifier: MIT
 */
#include <stdio.h>
#include <string.h>
#include "driver/uart.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "mic_board.h"

#define KEEPALIVE_MS     5000               /* the cable stream stops this long after the last 'S' */
#define FORMAT_VERSION   1

typedef struct {                            /* every field is naturally aligned, so there is no padding */
    char magic[4];                          /* "MICF" */
    uint8_t version;
    uint8_t mic;                            /* 1, 2, ... */
    uint16_t seq;                           /* counts frames, so the PC can see losses */
    uint16_t rate;                          /* samples per second */
    uint16_t count;                         /* samples that follow */
    int16_t pcm[MIC_FRAME_SAMPLES];
} live_frame_t;

_Static_assert(sizeof(live_frame_t) == 12 + 2 * MIC_FRAME_SAMPLES, "frame layout");

static live_config_t s_cfg;
static volatile int s_client = -1;

static int describe(char *buf, size_t n)
{
    int k = snprintf(buf, n, "\n#BOARD {\"name\":\"%s\",\"mics\":[", s_cfg.board);
    for (int m = 0; m < s_cfg.count; m++) {
        k += snprintf(buf + k, n - k, "%s{\"name\":\"%s\",\"ok\":%s}", m ? "," : "",
                      s_cfg.mics[m].name, s_cfg.mics[m].alive ? "true" : "false");
    }
    return k + snprintf(buf + k, n - k, "],\"wifi\":%s}\n", s_cfg.wifi_up && s_cfg.wifi_up() ? "true" : "false");
}

static bool send_all(int sock, const void *data, size_t n)
{
    return send(sock, data, n, 0) == (ssize_t)n;
}

static void live_task(void *arg)
{
    static live_frame_t fr = { .magic = { 'M', 'I', 'C', 'F' }, .version = FORMAT_VERSION,
                               .rate = MIC_SAMPLE_RATE, .count = MIC_FRAME_SAMPLES };
    static char text[384];
    uint16_t seq[MIC_MAX] = { 0 };
    bool cable = false, all = false;
    int mic = 0, shown = -1;                /* shown: microphone being sent, MIC_MAX = all of them, -1 = idle */
    TickType_t last_s = 0;
    while (mic < s_cfg.count - 1 && !s_cfg.mics[mic].rx) mic++;

    for (;;) {
        int sock = s_client;
        uint8_t c;
        for (int tcp = 0; tcp < 2; tcp++) {
            while (tcp ? sock >= 0 && recv(sock, &c, 1, MSG_DONTWAIT) == 1
                       : uart_read_bytes(UART_NUM_0, &c, 1, shown >= 0 ? 0 : pdMS_TO_TICKS(50)) == 1) {
                if (c >= '1' && c < '1' + s_cfg.count && s_cfg.mics[c - '1'].rx) {
                    mic = c - '1';
                    all = false;
                } else if (c == 'A') {
                    all = true;
                } else if (c == '?') {
                    int n = describe(text, sizeof(text));
                    if (tcp) send_all(sock, text, n); else uart_write_bytes(UART_NUM_0, text, n);
                } else if (!tcp && c == 'S') {
                    last_s = xTaskGetTickCount();
                    cable = true;
                } else if (!tcp && c == 'X') {
                    cable = false;
                }
            }
        }
        if (cable && xTaskGetTickCount() - last_s > pdMS_TO_TICKS(KEEPALIVE_MS)) cable = false;

        /* without a working driver mic_read() returns at once, and this loop would never let other tasks run */
        int show = s_cfg.mics[mic].rx && (cable || sock >= 0) ? (all ? MIC_MAX : mic) : -1;
        int first = all ? 0 : mic, last = all ? s_cfg.count - 1 : mic;
        if (show != shown) {
            if (shown < 0) memset(seq, 0, sizeof(seq));
            shown = show;
            led_mic(show);
            if (show < 0) continue;
            for (int m = first; m <= last; m++) {       /* drop old audio */
                for (int i = 0; i < 14 && mic_read(&s_cfg.mics[m], fr.pcm, MIC_FRAME_SAMPLES, 0) == MIC_FRAME_SAMPLES; i++) { }
            }
        }
        if (show < 0) continue;
        for (int m = first; m <= last; m++) {
            if (mic_read(&s_cfg.mics[m], fr.pcm, MIC_FRAME_SAMPLES, 1000) != MIC_FRAME_SAMPLES) continue;
            fr.mic = m + 1;
            fr.seq = seq[m]++;
            if (cable) uart_write_bytes(UART_NUM_0, &fr, sizeof(fr));
            if (sock >= 0 && !send_all(sock, &fr, sizeof(fr))) {
                s_client = -1;
                close(sock);
                sock = -1;
            }
        }
    }
}

bool live_attach(int sock)
{
    if (s_client >= 0) return false;
    struct timeval tv = { .tv_usec = 200000 };
    int one = 1;
    setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
    setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    s_client = sock;
    return true;
}

void live_start(const live_config_t *cfg)
{
    s_cfg = *cfg;
    esp_log_level_set("*", ESP_LOG_NONE);   /* only audio frames and answers from here on */
    fflush(stdout);
    uart_wait_tx_idle_polling(UART_NUM_0);
    ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0, 256, 8192, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_set_baudrate(UART_NUM_0, LIVE_BAUD(s_cfg.count)));
    xTaskCreate(live_task, "live", 4096, NULL, 6, NULL);
}
