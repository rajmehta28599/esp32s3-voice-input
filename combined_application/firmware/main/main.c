/*
 * Voice board firmware for the ESP32-S3 with 16 MB flash and 8 MB PSRAM (N16R8).
 * Microphones, pins and names are set with "idf.py menuconfig" -> Voice board.
 *
 * On every power-up or reset:
 *   1. sets its clock: saved Wi-Fi + NTP, else the timestamp of SYNC.TXT on the drive
 *   2. records from all microphones at the same time (LED on)
 *   3. checks each recording; a microphone with a wiring fault is reported and not saved
 *   4. saves the WAV files and STATUS.TXT, which appear as a USB drive on the native USB port
 *   5. offers live audio over the serial port and Wi-Fi (docs/protocol.md)
 *
 * Files the user can copy to the drive:
 *   WIFI.TXT    line 1 = Wi-Fi name, line 2 = password, line 3 = UTC offset such as +05:30 (optional).
 *               Saved into the chip at the next restart and then deleted from the drive.
 *   SYNC.TXT    any file: copy it to the drive, then restart to set the clock from the PC (used once)
 *
 * SPDX-License-Identifier: MIT
 */
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "esp_event.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_partition.h"
#include "esp_sntp.h"
#include "esp_vfs_fat.h"
#include "esp_wifi.h"
#include "lwip/sockets.h"
#include "mdns.h"
#include "nvs_flash.h"
#include "tinyusb.h"
#include "tinyusb_default_config.h"
#include "tinyusb_msc.h"
#include "wear_levelling.h"

#include "mic_board.h"

static const char *TAG = "voice_board";

#if !CONFIG_VOICE_IM69D128S && !CONFIG_VOICE_INMP441 && !CONFIG_VOICE_SPC18P8LM4H
#error "Choose at least one microphone: idf.py menuconfig -> Voice board"
#endif

static mic_t mics[] = {
#if CONFIG_VOICE_IM69D128S
    { .name = "IM69D128S", .bus = MIC_PDM, .clk = CONFIG_VOICE_PDM_CLOCK_GPIO, .data = CONFIG_VOICE_IM69D128S_DATA_GPIO },
#endif
#if CONFIG_VOICE_INMP441
    { .name = "INMP441", .bus = MIC_I2S, .clk = CONFIG_VOICE_I2S_SCK_GPIO, .data = CONFIG_VOICE_I2S_SD_GPIO,
      .ws = CONFIG_VOICE_I2S_WS_GPIO },
#endif
#if CONFIG_VOICE_SPC18P8LM4H
    { .name = "SPC18P8LM4H", .bus = MIC_PDM, .clk = CONFIG_VOICE_PDM_CLOCK_GPIO, .data = CONFIG_VOICE_SPC18P8LM4H_DATA_GPIO },
#endif
};
#define N_MICS           (int)(sizeof(mics) / sizeof(mics[0]))

#define BOARD_NAME       CONFIG_VOICE_BOARD_NAME
#define REC_SAMPLES      ((size_t)MIC_SAMPLE_RATE * CONFIG_VOICE_RECORD_SECONDS)
#define REC_BYTES        (REC_SAMPLES * sizeof(int16_t))
#define STORE_MOUNT      "/storage"
#define MIN_FREE_BYTES   (N_MICS * (REC_BYTES + 64 * 1024))
#define LIVE_PORT        8083
#define WIFI_WAIT_MS     12000
#define SNTP_WAIT_MS     15000
#define MIN_VALID_TIME   1700000000         /* 2023-11-14: anything earlier is not a real clock */
#define WIFI_GOT_IP_BIT  BIT0

static int16_t *rec_buf[N_MICS];
static size_t rec_len[N_MICS];
static mic_health_t health[N_MICS];

static wl_handle_t s_wl = WL_INVALID_HANDLE;
static tinyusb_msc_storage_handle_t s_store;
static EventGroupHandle_t s_wifi_ev;         /* set once Wi-Fi is configured */
static char s_ssid[33];
static bool clock_ok;
static int32_t utc_offset_s = CONFIG_VOICE_UTC_OFFSET_MIN * 60;
static char time_source[80] = "none (no clock: file names use a counter)";
static char run_base[64];                    /* VOICE_<date>_<time> or VOICE_nnnn, chosen once the clock is set */

/* ---------- Settings kept in the chip ---------- */
static void load_utc_offset(void)
{
    nvs_handle_t h;
    if (nvs_open("voice", NVS_READONLY, &h) != ESP_OK) return;
    nvs_get_i32(h, "utc_offset", &utc_offset_s);
    nvs_close(h);
}

/* "+05:30", "-04:00" or "2" */
static void save_utc_offset(const char *text)
{
    int hh = 0, mm = 0;
    if (sscanf(text, "%d:%d", &hh, &mm) < 1 || abs(hh) > 14 || mm < 0 || mm > 59) return;
    utc_offset_s = hh * 3600 + (strchr(text, '-') ? -mm : mm) * 60;
    nvs_handle_t h;
    if (nvs_open("voice", NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_i32(h, "utc_offset", utc_offset_s);
    nvs_commit(h);
    nvs_close(h);
}

/* ---------- Wi-Fi and clock ---------- */
static void local_time(time_t utc, struct tm *out)
{
    time_t t = utc + utc_offset_s;
    gmtime_r(&t, out);
}

static void wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)) {
        xEventGroupClearBits(s_wifi_ev, WIFI_GOT_IP_BIT);
        esp_wifi_connect();                          /* keeps trying for as long as the board is on */
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_wifi_ev, WIFI_GOT_IP_BIT);
    }
}

static bool read_line(FILE *f, char *out, size_t n)
{
    char line[128];
    if (!fgets(line, sizeof(line), f)) return false;
    line[strcspn(line, "\r\n")] = '\0';
    strlcpy(out, line, n);
    return true;
}

static bool read_wifi_file(char *ssid, size_t ssid_len, char *pass, size_t pass_len, char *tz, size_t tz_len)
{
    ssid[0] = pass[0] = tz[0] = '\0';
    FILE *f = fopen(STORE_MOUNT "/WIFI.TXT", "r");
    if (!f) return false;
    bool ok = read_line(f, ssid, ssid_len) && ssid[0] && read_line(f, pass, pass_len);
    if (ok) read_line(f, tz, tz_len);
    fclose(f);
    return ok;
}

/* Starts Wi-Fi with new credentials, or (ssid NULL) with the ones saved earlier in the chip's own flash. */
static bool wifi_begin(const char *ssid, const char *pass)
{
    s_wifi_ev = xEventGroupCreate();
    esp_netif_create_default_wifi_sta();
    wifi_init_config_t wc = WIFI_INIT_CONFIG_DEFAULT();
    if (esp_wifi_init(&wc) != ESP_OK) return false;
    esp_wifi_set_mode(WIFI_MODE_STA);
    wifi_config_t cfg = { 0 };
    if (ssid) {
        strncpy((char *)cfg.sta.ssid, ssid, sizeof(cfg.sta.ssid));
        strncpy((char *)cfg.sta.password, pass, sizeof(cfg.sta.password));
        if (esp_wifi_set_config(WIFI_IF_STA, &cfg) != ESP_OK) return false;     /* also saves them in NVS */
    } else if (esp_wifi_get_config(WIFI_IF_STA, &cfg) != ESP_OK || cfg.sta.ssid[0] == 0) {
        return false;
    }
    memcpy(s_ssid, cfg.sta.ssid, sizeof(cfg.sta.ssid));
    esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event, NULL, NULL);
    esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_event, NULL, NULL);
    esp_wifi_start();
    esp_wifi_set_ps(WIFI_PS_NONE);                   /* steady live audio */
    return true;
}

static bool wifi_up(void)
{
    return s_wifi_ev && (xEventGroupGetBits(s_wifi_ev) & WIFI_GOT_IP_BIT);
}

static bool clock_from_wifi(void)
{
    if (!(xEventGroupWaitBits(s_wifi_ev, WIFI_GOT_IP_BIT, pdFALSE, pdTRUE, pdMS_TO_TICKS(WIFI_WAIT_MS)) & WIFI_GOT_IP_BIT)) {
        ESP_LOGW(TAG, "Wi-Fi '%s' not reached yet, still trying in the background", s_ssid);
        return false;
    }
    esp_sntp_setoperatingmode(SNTP_OPMODE_POLL);
    esp_sntp_setservername(0, "pool.ntp.org");
    esp_sntp_init();
    for (int i = 0; i < SNTP_WAIT_MS / 500 && time(NULL) <= MIN_VALID_TIME; i++) vTaskDelay(pdMS_TO_TICKS(500));
    return time(NULL) > MIN_VALID_TIME;
}

/* The timestamp of SYNC.TXT, which the PC wrote when the file was copied. */
static bool clock_from_sync_file(void)
{
    struct stat st;
    if (stat(STORE_MOUNT "/SYNC.TXT", &st) != 0 || st.st_mtime < MIN_VALID_TIME) return false;
    struct timeval tv = { .tv_sec = st.st_mtime };
    settimeofday(&tv, NULL);
    /* use it once: at a later start this time would be wrong */
    unlink(STORE_MOUNT "/SYNC_USED.TXT");
    rename(STORE_MOUNT "/SYNC.TXT", STORE_MOUNT "/SYNC_USED.TXT");
    return true;
}

static void setup_clock(void)
{
    char ssid[33], pass[65], tz[16];
    bool file = read_wifi_file(ssid, sizeof(ssid), pass, sizeof(pass), tz, sizeof(tz));
    if (wifi_begin(file ? ssid : NULL, pass)) {
        if (file) {
            save_utc_offset(tz);
            unlink(STORE_MOUNT "/WIFI.TXT");         /* do not leave the password on the drive */
            ESP_LOGI(TAG, "Wi-Fi '%s' saved, WIFI.TXT removed from the drive", ssid);
        }
        if (clock_from_wifi()) {
            clock_ok = true;
            snprintf(time_source, sizeof(time_source), "NTP over Wi-Fi '%s'", s_ssid);
            return;
        }
    }
    if (clock_from_sync_file()) {
        clock_ok = true;
        strlcpy(time_source, "PC clock (timestamp of SYNC.TXT)", sizeof(time_source));
    }
}

/* ---------- Storage: FAT on the flash partition "storage" ---------- */
static esp_err_t storage_begin(void)
{
    const esp_partition_t *part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_FAT, "storage");
    if (!part) return ESP_ERR_NOT_FOUND;
    esp_err_t err = wl_mount(part, &s_wl);
    if (err != ESP_OK) return err;

    tinyusb_msc_driver_config_t dc = { 0 };
    err = tinyusb_msc_install_driver(&dc);
    if (err != ESP_OK) return err;

    static char base[] = STORE_MOUNT;
    tinyusb_msc_storage_config_t sc = { 0 };
    sc.medium.wl_handle = s_wl;
    sc.mount_point = TINYUSB_MSC_STORAGE_MOUNT_APP;      /* the board writes first, the PC sees the drive later */
    sc.fat_fs.base_path = base;
    sc.fat_fs.config.format_if_mount_failed = true;      /* first use: format the flash */
    sc.fat_fs.config.max_files = 4;
    sc.fat_fs.config.allocation_unit_size = 4096;
    return tinyusb_msc_new_storage_spiflash(&sc, &s_store);
}

static uint32_t next_counter(void)
{
    uint32_t max = 0;
    DIR *d = opendir(STORE_MOUNT);
    if (!d) return 1;
    struct dirent *e;
    while ((e = readdir(d)) != NULL) {
        unsigned n;
        if (strlen(e->d_name) > 10 && e->d_name[10] == '_' && sscanf(e->d_name, "VOICE_%4u", &n) == 1 && n > max) max = n;
    }
    closedir(d);
    return max + 1;
}

static bool base_exists(const char *base)
{
    size_t n = strlen(base);
    DIR *d = opendir(STORE_MOUNT);
    if (!d) return false;
    struct dirent *e;
    bool hit = false;
    while (!hit && (e = readdir(d)) != NULL) hit = strncmp(e->d_name, base, n) == 0 && e->d_name[n] == '_';
    closedir(d);
    return hit;
}

static void choose_name(void)
{
    if (!clock_ok) {
        snprintf(run_base, sizeof(run_base), "VOICE_%04lu", (unsigned long)next_counter());
        return;
    }
    time_t now = time(NULL);
    do {                                                 /* never overwrite a recording */
        struct tm t;
        local_time(now++, &t);
        strftime(run_base, sizeof(run_base), "VOICE_%Y%m%d_%H%M%S", &t);
    } while (base_exists(run_base));
}

/* Only the board's own files: the user may keep others on the drive. */
static bool is_recording(const char *name)
{
    return strncmp(name, "VOICE_", 6) == 0 && name[6] >= '0' && name[6] <= '9';
}

/* "VOICE_xxx" from "VOICE_xxx_NAME.wav" */
static void base_of(const char *name, char *out, size_t n)
{
    const char *m = strrchr(name, '_');
    size_t len = m ? (size_t)(m - name) : strlen(name);
    if (len >= n) len = n - 1;
    memcpy(out, name, len);
    out[len] = '\0';
}

/* Deletes the oldest recordings (smallest name) until there is room for a new one. */
static void make_room(void)
{
    for (int guard = 0; guard < 64; guard++) {
        uint64_t total = 0, freeb = 0;
        if (esp_vfs_fat_info(STORE_MOUNT, &total, &freeb) != ESP_OK || freeb >= MIN_FREE_BYTES) return;
        char oldest[64] = "", b[64];
        DIR *d = opendir(STORE_MOUNT);
        if (!d) return;
        struct dirent *e;
        while ((e = readdir(d)) != NULL) {
            if (!is_recording(e->d_name)) continue;
            base_of(e->d_name, b, sizeof(b));
            if (!oldest[0] || strcmp(b, oldest) < 0) strlcpy(oldest, b, sizeof(oldest));
        }
        if (!oldest[0]) {
            closedir(d);
            return;
        }
        ESP_LOGW(TAG, "storage low, deleting recording %s", oldest);
        rewinddir(d);
        while ((e = readdir(d)) != NULL) {
            if (!is_recording(e->d_name)) continue;
            base_of(e->d_name, b, sizeof(b));
            if (strcmp(b, oldest) == 0) {
                char path[320];
                snprintf(path, sizeof(path), "%s/%s", STORE_MOUNT, e->d_name);
                unlink(path);
            }
        }
        closedir(d);
    }
}

static void put32(FILE *f, uint32_t v) { uint8_t b[4] = { v, v >> 8, v >> 16, v >> 24 }; fwrite(b, 1, 4, f); }
static void put16(FILE *f, uint16_t v) { uint8_t b[2] = { v, v >> 8 }; fwrite(b, 1, 2, f); }

static esp_err_t write_wav(const char *path, const int16_t *pcm, uint32_t bytes)
{
    FILE *f = fopen(path, "wb");
    if (!f) return ESP_FAIL;
    fwrite("RIFF", 1, 4, f); put32(f, 36 + bytes); fwrite("WAVE", 1, 4, f);
    fwrite("fmt ", 1, 4, f); put32(f, 16); put16(f, 1); put16(f, 1);     /* PCM, mono */
    put32(f, MIC_SAMPLE_RATE); put32(f, MIC_SAMPLE_RATE * 2); put16(f, 2); put16(f, 16);
    fwrite("data", 1, 4, f); put32(f, bytes);
    size_t w = fwrite(pcm, 1, bytes, f);
    return fclose(f) == 0 && w == bytes ? ESP_OK : ESP_FAIL;
}

static void save_recordings(void)
{
    for (int m = 0; m < N_MICS; m++) {
        if (!mics[m].alive) {
            ESP_LOGW(TAG, "microphone %d (%s) not saved: %s", m + 1, mics[m].name, health[m].fault);
            continue;
        }
        char path[128];
        snprintf(path, sizeof(path), STORE_MOUNT "/%s_%s.wav", run_base, mics[m].name);
        esp_err_t e = write_wav(path, rec_buf[m], rec_len[m] * sizeof(int16_t));
        ESP_LOGI(TAG, "%s: %s", path, e == ESP_OK ? "saved" : "SAVING FAILED");
    }
}

static void write_status(void)
{
    FILE *f = fopen(STORE_MOUNT "/STATUS.TXT", "w");
    if (!f) return;
    char ts[32] = "not set";
    if (clock_ok) {
        struct tm t;
        local_time(time(NULL), &t);
        strftime(ts, sizeof(ts), "%Y-%m-%d %H:%M:%S", &t);
    }
    fprintf(f, "Board: " BOARD_NAME "\nClock: %s\nTime source: %s\n", ts, time_source);
    if (!s_ssid[0]) fprintf(f, "Wi-Fi: not set (put WIFI.TXT here: line 1 = name, line 2 = password, then restart)\n");
    else fprintf(f, "Wi-Fi: '%s' %s\n", s_ssid, wifi_up() ? "connected, live audio at " BOARD_NAME ".local" : "NOT connected");
    fprintf(f, "Recording: %s\n\n", run_base);
    for (int m = 0; m < N_MICS; m++) {
        fprintf(f, "Microphone %d %s: ", m + 1, mics[m].name);
        if (mics[m].alive) fprintf(f, "OK, saved %s_%s.wav (rms %.0f)\n", run_base, mics[m].name, health[m].rms);
        else fprintf(f, "FAULT, no file saved: %s (min %d, max %d, rms %.0f, pinned %.0f%%)\n",
                     health[m].fault, health[m].min, health[m].max, health[m].rms, health[m].pinned * 100);
    }
    fclose(f);
}

/* ---------- Live audio over Wi-Fi: one listener at a time, no encryption or login (trusted networks only) ---------- */
static void net_task(void *arg)
{
    mdns_init();
    mdns_hostname_set(BOARD_NAME);
    mdns_instance_name_set(BOARD_NAME " microphones");
    mdns_service_add(NULL, "_voice-mic", "_tcp", LIVE_PORT, NULL, 0);
    int srv = socket(AF_INET, SOCK_STREAM, 0), one = 1;
    struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(LIVE_PORT), .sin_addr.s_addr = htonl(INADDR_ANY) };
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    if (srv < 0 || bind(srv, (struct sockaddr *)&a, sizeof(a)) || listen(srv, 1)) {
        vTaskDelete(NULL);
        return;
    }
    for (;;) {
        int c = accept(srv, NULL, NULL);
        if (c < 0) vTaskDelay(pdMS_TO_TICKS(500));
        else if (!live_attach(c)) close(c);
    }
}

/* ---------- Start ---------- */
void app_main(void)
{
    esp_err_t e = nvs_flash_init();
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }
    load_utc_offset();
    esp_netif_init();
    esp_event_loop_create_default();

    esp_err_t storage = storage_begin();
    ESP_LOGI(TAG, "storage: %s", esp_err_to_name(storage));
    if (storage == ESP_OK) setup_clock();
    ESP_LOGI(TAG, "time source: %s", time_source);
    ESP_LOGI(TAG, "status LED: %s", esp_err_to_name(led_init(CONFIG_VOICE_LED_GPIO)));

    for (int m = 0; m < N_MICS; m++) {
        rec_buf[m] = heap_caps_malloc(REC_BYTES, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    }
    e = mic_open(mics, N_MICS);
    for (int m = 0; m < N_MICS; m++) ESP_LOGI(TAG, "microphone %d (%s): %s", m + 1, mics[m].name, mics[m].rx ? "started" : esp_err_to_name(e));
    if (storage == ESP_OK) choose_name();
    vTaskDelay(pdMS_TO_TICKS(1000));                     /* let the microphones start */

    ESP_LOGI(TAG, "recording all microphones for %d s", CONFIG_VOICE_RECORD_SECONDS);
    led_mic(N_MICS > 1 ? MIC_MAX : 0);
    for (size_t at = 0; at < REC_SAMPLES; at += MIC_FRAME_SAMPLES) {
        for (int m = 0; m < N_MICS; m++) {               /* a microphone that stopped delivering is not read again */
            if (rec_buf[m] && rec_len[m] == at) rec_len[m] += mic_read(&mics[m], rec_buf[m] + at, MIC_FRAME_SAMPLES, 1000);
        }
    }
    led_mic(-1);
    for (int m = 0; m < N_MICS; m++) {
        mics[m].alive = mic_check(rec_buf[m], rec_len[m], &health[m]);
        ESP_LOGI(TAG, "microphone %d: %s (rms %.0f)", m + 1, mics[m].alive ? "OK" : health[m].fault, health[m].rms);
    }

    if (storage == ESP_OK) {
        make_room();
        save_recordings();
        write_status();
        tinyusb_msc_set_storage_mount_point(s_store, TINYUSB_MSC_STORAGE_MOUNT_USB);
        tinyusb_config_t usb = TINYUSB_DEFAULT_CONFIG();
        ESP_LOGI(TAG, "USB drive: %s", esp_err_to_name(tinyusb_driver_install(&usb)));
    }
    for (int m = 0; m < N_MICS; m++) heap_caps_free(rec_buf[m]);

    ESP_LOGI(TAG, "ready, the serial port now changes to %d baud for live audio", LIVE_BAUD(N_MICS));
    live_config_t cfg = { .board = BOARD_NAME, .mics = mics, .count = N_MICS, .wifi_up = wifi_up };
    live_start(&cfg);
    if (s_ssid[0]) xTaskCreate(net_task, "net", 4096, NULL, 5, NULL);
}
