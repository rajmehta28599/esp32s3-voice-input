cmake_minimum_required(VERSION 3.16)
set(EXTRA_COMPONENT_DIRS "../../components")
set(COMPONENTS main)                        # build only what the test needs
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(test_spc18p8lm4h)
