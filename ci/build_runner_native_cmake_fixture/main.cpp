#include <iostream>

int answer();

int main() {
    if (answer() != 42) {
        return 1;
    }
    std::cout << "CMake fixture: PASS\\n";
    return 0;
}
