cmake_minimum_required(VERSION 3.20)
project(UnfoldNativeFixture LANGUAGES CXX)

enable_testing()

add_executable(unfold-cmake-fixture main.cpp helper.cpp)
target_compile_features(unfold-cmake-fixture PRIVATE cxx_std_20)

add_test(NAME native-answer-check COMMAND unfold-cmake-fixture)
