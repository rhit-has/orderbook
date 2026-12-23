cmake_minimum_required(VERSION 3.15)
project(orderbook CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release)
endif()
find_package(Threads REQUIRED)

add_library(orderbook_lib
    src/PriceLevel.cpp
    src/OrderBook.cpp
)
target_include_directories(orderbook_lib PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)

add_library(quant_lib
    src/quant/market_data.cpp
    src/quant/model.cpp
    src/quant/strategy.cpp
    src/quant/backtest.cpp
)
target_include_directories(quant_lib PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)

add_executable(orderbook_demo src/main.cpp)
target_link_libraries(orderbook_demo orderbook_lib)

add_executable(book_bridge src/book_bridge.cpp)
target_link_libraries(book_bridge orderbook_lib)

add_executable(qt src/quant/main.cpp)
target_link_libraries(qt quant_lib)

add_executable(bench_orderbook bench/bench_orderbook.cpp)
target_link_libraries(bench_orderbook orderbook_lib Threads::Threads)

enable_testing()
add_executable(orderbook_tests tests/test_orderbook.cpp)
target_link_libraries(orderbook_tests orderbook_lib)
add_test(NAME orderbook_tests COMMAND orderbook_tests)

add_executable(flat_book_tests tests/test_flat_book.cpp)
target_link_libraries(flat_book_tests orderbook_lib Threads::Threads)
add_test(NAME flat_book_tests COMMAND flat_book_tests)

add_executable(quant_tests tests/test_quant.cpp)
target_link_libraries(quant_tests quant_lib)
add_test(NAME quant_tests COMMAND quant_tests)
