#define _GNU_SOURCE
#include "unfold_seccomp_filter.h"

#include <unistd.h>

__attribute__((constructor(101)))
static void unfold_install_filter_before_program_entry(void) {
    if (unfold_install_job_filter() != 0) {
        _exit(126);
    }
}
