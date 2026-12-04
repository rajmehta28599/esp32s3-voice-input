idf_component_register(SRCS "mic.c" "led.c" "live.c" "mic_test.c"
                       INCLUDE_DIRS "include"
                       REQUIRES esp_driver_i2s
                       PRIV_REQUIRES esp_driver_rmt esp_driver_uart esp_rom lwip)
