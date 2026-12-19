cmake_minimum_required(VERSION 3.18)
project(amadeus_pocket LANGUAGES C CXX)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
foreach(opt BUILD_SHARED_LIBS GGML_NATIVE GGML_OPENMP GGML_LLAMAFILE GGML_CCACHE
            GGML_AVX GGML_AVX2 GGML_FMA GGML_F16C LLAMA_BUILD_COMMON LLAMA_BUILD_TESTS
            LLAMA_BUILD_EXAMPLES LLAMA_BUILD_SERVER LLAMA_CURL)
    set(${opt} OFF CACHE BOOL "" FORCE)
endforeach()
add_subdirectory("${LLAMA_SOURCE}" engine EXCLUDE_FROM_ALL)
add_library(amadeus_pocket SHARED pocket.cpp)
target_compile_features(amadeus_pocket PRIVATE cxx_std_17)
target_link_libraries(amadeus_pocket PRIVATE llama)
