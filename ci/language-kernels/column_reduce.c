#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Exact count, sum, min and max of one integer per line. */

int main(void) {
    int64_t count = 0;
    int64_t sum = 0;
    int64_t min_value = 0;
    int64_t max_value = 0;
    char line[128];

    while (fgets(line, sizeof line, stdin) != NULL) {
        if (line[0] == '\n' || line[0] == '\0') {
            continue;
        }
        if (strchr(line, '\n') == NULL && !feof(stdin)) {
            fprintf(stderr, "token too long\n");
            return 2;
        }
        errno = 0;
        char *end = NULL;
        long long value = strtoll(line, &end, 10);
        if (errno != 0 || end == line) {
            fprintf(stderr, "not an integer\n");
            return 2;
        }
        while (*end == ' ' || *end == '\t' || *end == '\n' || *end == '\r') {
            end++;
        }
        if (*end != '\0') {
            fprintf(stderr, "not an integer\n");
            return 2;
        }
        if ((value > 0 && sum > INT64_MAX - value) || (value < 0 && sum < INT64_MIN - value)) {
            fprintf(stderr, "overflow\n");
            return 2;
        }
        if (count == 0) {
            min_value = value;
            max_value = value;
        } else {
            if (value < min_value) min_value = value;
            if (value > max_value) max_value = value;
        }
        sum += value;
        count++;
    }
    if (count == 0) {
        fprintf(stderr, "empty\n");
        return 2;
    }
    printf("%" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 "\n", count, sum, min_value, max_value);
    return 0;
}
