cmake_minimum_required(VERSION 3.15...3.30)
project(python_lbm_core LANGUAGES CXX)

find_package(Python 3.9 REQUIRED COMPONENTS Interpreter Development.Module)
find_package(nanobind CONFIG REQUIRED)

nanobind_add_module(_core NB_STATIC cpp/core.cpp)
target_include_directories(_core PRIVATE cpp/third_party)
target_compile_features(_core PRIVATE cxx_std_17)

if(MSVC)
    target_compile_options(_core PRIVATE /O2)
else()
    target_compile_options(_core PRIVATE -O3 -mavx2 -mfma -fno-math-errno)
    if(WIN32)
        target_link_options(_core PRIVATE -static-libgcc -static-libstdc++)
    endif()
endif()

install(TARGETS _core LIBRARY DESTINATION python_lbm)
