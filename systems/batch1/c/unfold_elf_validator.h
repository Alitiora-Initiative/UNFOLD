#ifndef UNFOLD_ELF_VALIDATOR_H
#define UNFOLD_ELF_VALIDATOR_H

#include <elf.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int unfold_validate_dynamic_elf(const char *rootfs, const char *relative_path) {
    char executable_path[PATH_MAX];
    const int path_length = snprintf(executable_path, sizeof(executable_path),
                                     "%s%s", rootfs, relative_path);
    if (path_length < 0 || (size_t)path_length >= sizeof(executable_path)) return -1;
    const int fd = open(executable_path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return -1;
    struct stat status;
    if (fstat(fd, &status) != 0 || !S_ISREG(status.st_mode)
        || (status.st_mode & (S_ISUID | S_ISGID)) != 0
        || status.st_size < (off_t)sizeof(Elf64_Ehdr)) {
        close(fd);
        return -1;
    }
    Elf64_Ehdr header;
    if (pread(fd, &header, sizeof(header), 0) != (ssize_t)sizeof(header)) {
        close(fd);
        return -1;
    }
#if defined(__x86_64__)
    const uint16_t expected_machine = EM_X86_64;
#elif defined(__aarch64__)
    const uint16_t expected_machine = EM_AARCH64;
#endif
    if (memcmp(header.e_ident, ELFMAG, SELFMAG) != 0
        || header.e_ident[EI_CLASS] != ELFCLASS64
        || header.e_ident[EI_DATA] != ELFDATA2LSB
        || header.e_machine != expected_machine
        || (header.e_type != ET_EXEC && header.e_type != ET_DYN)
        || header.e_phentsize != sizeof(Elf64_Phdr)
        || header.e_phnum == 0 || header.e_phnum > 128) {
        close(fd);
        return -1;
    }
    const uint64_t table_size = (uint64_t)header.e_phnum * sizeof(Elf64_Phdr);
    if (header.e_phoff > (uint64_t)status.st_size
        || table_size > (uint64_t)status.st_size - header.e_phoff) {
        close(fd);
        return -1;
    }
    int found_interpreter = 0;
    for (uint16_t index = 0; index < header.e_phnum; ++index) {
        Elf64_Phdr segment;
        const off_t offset = (off_t)(header.e_phoff + (uint64_t)index * sizeof(segment));
        if (pread(fd, &segment, sizeof(segment), offset) != (ssize_t)sizeof(segment)) {
            close(fd);
            return -1;
        }
        if (segment.p_type != PT_INTERP) continue;
        if (segment.p_filesz < 2 || segment.p_filesz >= PATH_MAX
            || segment.p_offset > (uint64_t)status.st_size
            || segment.p_filesz > (uint64_t)status.st_size - segment.p_offset) {
            close(fd);
            return -1;
        }
        char interpreter[PATH_MAX];
        if (pread(fd, interpreter, (size_t)segment.p_filesz,
                  (off_t)segment.p_offset) != (ssize_t)segment.p_filesz) {
            close(fd);
            return -1;
        }
        if (interpreter[0] != '/' || interpreter[segment.p_filesz - 1] != '\0') {
            close(fd);
            return -1;
        }
        char loader_path[PATH_MAX];
        const int loader_length = snprintf(loader_path, sizeof(loader_path),
                                           "%s%s", rootfs, interpreter);
        if (loader_length < 0 || (size_t)loader_length >= sizeof(loader_path)) {
            close(fd);
            return -1;
        }
        const int loader_fd = open(loader_path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (loader_fd < 0) {
            close(fd);
            return -1;
        }
        struct stat loader_status;
        const int loader_valid = fstat(loader_fd, &loader_status) == 0
            && S_ISREG(loader_status.st_mode);
        close(loader_fd);
        if (!loader_valid) {
            close(fd);
            return -1;
        }
        found_interpreter = 1;
        break;
    }
    close(fd);
    return found_interpreter ? 0 : -1;
}

#endif
