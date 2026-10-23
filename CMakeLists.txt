cmake_minimum_required(VERSION 3.15)
project(snoopdoc LANGUAGES CXX)

find_package(Python COMPONENTS Interpreter Development.Module REQUIRED)
find_package(nanobind CONFIG REQUIRED)
find_package(cmark-gfm CONFIG REQUIRED)

nanobind_add_module(_core src/core.cpp)
target_link_libraries(_core PRIVATE cmark-gfm::cmark-gfm-extensions)

install(TARGETS _core DESTINATION snoopdoc)
