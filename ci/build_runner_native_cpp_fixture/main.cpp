#include <iostream>

int main() {
    constexpr int answer = 6 * 7;
    if (answer != 42) {
        return 1;
    }
    std::cout << "C++ fixture: PASS\\n";
    return 0;
}
