# SPDX-FileCopyrightText: 2026 Carl Schwan <carl@carlschwan.eu>
# SPDX-License-Identifier: BSD-2-Clause

cmake_minimum_required(VERSION 3.20)
project(MaterialSymbolsIcons VERSION 0.1.0 LANGUAGES NONE)

if(CMAKE_SOURCE_DIR STREQUAL CMAKE_BINARY_DIR)
    message(FATAL_ERROR "Use an out-of-source build: cmake -S . -B build")
endif()

set(CMAKE_INSTALL_DATADIR "share" CACHE PATH "Architecture independent data directory")
if(NOT CMAKE_INSTALL_DATADIR)
    set(CMAKE_INSTALL_DATADIR "share" CACHE PATH "Architecture independent data directory" FORCE)
endif()
include(CTest)

option(MATERIAL_SYMBOLS_REGENERATE "Generate icons from the upstream checkout" OFF)

set(MATERIAL_SYMBOLS_SOURCE "${CMAKE_CURRENT_SOURCE_DIR}/../material-design-icons"
    CACHE PATH "Path to the Google Material Design Icons checkout")
set(MATERIAL_SYMBOLS_FAMILY "rounded" CACHE STRING "Material Symbols style")
set_property(CACHE MATERIAL_SYMBOLS_FAMILY PROPERTY STRINGS outlined rounded sharp)
set(MATERIAL_SYMBOLS_WEIGHT "300" CACHE STRING "Material Symbols stroke weight")
set_property(CACHE MATERIAL_SYMBOLS_WEIGHT PROPERTY STRINGS 100 200 300 400 500 600 700)
set(MATERIAL_SYMBOLS_GRAD "0" CACHE STRING "Material Symbols grade")
set_property(CACHE MATERIAL_SYMBOLS_GRAD PROPERTY STRINGS -25 0 200)
set(MATERIAL_SYMBOLS_FILL "0" CACHE STRING "Material Symbols fill axis")
set_property(CACHE MATERIAL_SYMBOLS_FILL PROPERTY STRINGS 0 1)
set(MATERIAL_SYMBOLS_BREEZE_DIR "" CACHE PATH "Optional Breeze Dark icon directory for color 32+ icons")
if(MATERIAL_SYMBOLS_REGENERATE
        OR NOT MATERIAL_SYMBOLS_FAMILY STREQUAL "rounded"
        OR NOT MATERIAL_SYMBOLS_WEIGHT STREQUAL "300"
        OR NOT MATERIAL_SYMBOLS_GRAD STREQUAL "0"
        OR NOT MATERIAL_SYMBOLS_FILL STREQUAL "0"
        OR NOT MATERIAL_SYMBOLS_BREEZE_DIR STREQUAL "")
    find_package(Python3 3.9 REQUIRED COMPONENTS Interpreter)
    set(theme_dir "${CMAKE_CURRENT_BINARY_DIR}/material-symbols")
    set(breeze_args)
    if(NOT MATERIAL_SYMBOLS_BREEZE_DIR STREQUAL "")
        set(breeze_args --breeze-dir "${MATERIAL_SYMBOLS_BREEZE_DIR}")
    endif()
    add_custom_command(
        OUTPUT "${theme_dir}/index.theme"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/generate.py"
                --source "${MATERIAL_SYMBOLS_SOURCE}"
                --family "${MATERIAL_SYMBOLS_FAMILY}"
                --weight "${MATERIAL_SYMBOLS_WEIGHT}"
                --grad "${MATERIAL_SYMBOLS_GRAD}"
                --fill "${MATERIAL_SYMBOLS_FILL}"
                ${breeze_args}
                --mapping "${CMAKE_CURRENT_SOURCE_DIR}/icons.json"
                --output "${theme_dir}"
        DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/icons.json"
                "${CMAKE_CURRENT_SOURCE_DIR}/tools/generate.py"
        COMMENT "Generating Material Symbols icon theme"
        VERBATIM
    )
    add_custom_target(material-icons ALL DEPENDS "${theme_dir}/index.theme")
else()
    set(theme_dir "${CMAKE_CURRENT_SOURCE_DIR}/icons")
    add_custom_target(material-icons ALL DEPENDS "${theme_dir}/index.theme")
endif()

install(DIRECTORY "${theme_dir}/" DESTINATION "${CMAKE_INSTALL_DATADIR}/icons/kde-material-icons"
    PATTERN ".material-symbols-generated" EXCLUDE)

install(FILES LICENSES/Apache-2.0.txt REUSE.toml
    DESTINATION "${CMAKE_INSTALL_DATADIR}/licenses/kde-material-icons")
