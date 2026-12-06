#include <stdio.h>

int main(void) {
    const int answer = 40 + 2;
    if (answer != 42) {
        return 1;
    }
    puts("C fixture: PASS");
    return 0;
}
