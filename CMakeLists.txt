cmake_minimum_required(VERSION 3.15)
project(orderbook CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(orderbook_lib
    src/PriceLevel.cpp
    src/OrderBook.cpp
)
target_include_directories(orderbook_lib PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)

add_executable(orderbook_demo src/main.cpp)
target_link_libraries(orderbook_demo orderbook_lib)

enable_testing()
add_executable(orderbook_tests tests/test_orderbook.cpp)
target_link_libraries(orderbook_tests orderbook_lib)
add_test(NAME orderbook_tests COMMAND orderbook_tests)
