#ifndef UNFOLD_ELF_VALIDATOR_H
#define UNFOLD_ELF_VALIDATOR_H

#include <elf.h>
#include <fcntl.h>
#include <linux/openat2.h>
#include <limits.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

static int unfold_open_rootfs_file(const char *rootfs, const char *absolute_path) {
    if (absolute_path == NULL || absolute_path[0] != '/'
        || strlen(absolute_path) >= PATH_MAX || strstr(absolute_path, "//") != NULL) return -1;
    const char *segment = absolute_path + 1;
    for (const char *cursor = segment;; ++cursor) {
        if (*cursor == '/' || *cursor == '\0') {
            const size_t length = (size_t)(cursor - segment);
            if (length == 0 || (length == 1 && segment[0] == '.')
                || (length == 2 && segment[0] == '.' && segment[1] == '.')) return -1;
            if (*cursor == '\0') break;
            segment = cursor + 1;
        }
    }
    const int root_fd = open(rootfs, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (root_fd < 0) return -1;
#ifdef SYS_openat2
    struct open_how how = {
        .flags = O_RDONLY | O_CLOEXEC,
        .resolve = RESOLVE_IN_ROOT | RESOLVE_NO_MAGICLINKS,
    };
    const int fd = (int)syscall(SYS_openat2, root_fd, absolute_path + 1, &how, sizeof(how));
#else
    const int fd = -1;
#endif
    close(root_fd);
    return fd;
}

static int unfold_reject_early_elf_code(int fd, const Elf64_Ehdr *header,
                                        const struct stat *status) {
    if (header->e_phentsize != sizeof(Elf64_Phdr) || header->e_phnum == 0
        || header->e_phnum > 128) return -1;
    const uint64_t table_size = (uint64_t)header->e_phnum * sizeof(Elf64_Phdr);
    if (header->e_phoff > (uint64_t)status->st_size
        || table_size > (uint64_t)status->st_size - header->e_phoff) return -1;

    uint64_t preinit_address = 0;
    uint64_t preinit_size = 0;
    for (uint16_t index = 0; index < header->e_phnum; ++index) {
        Elf64_Phdr segment;
        const off_t offset = (off_t)(header->e_phoff + (uint64_t)index * sizeof(segment));
        if (pread(fd, &segment, sizeof(segment), offset) != (ssize_t)sizeof(segment)) return -1;
        if (segment.p_type != PT_DYNAMIC) continue;
        if (segment.p_filesz > UINT64_C(1048576)
            || segment.p_offset > (uint64_t)status->st_size
            || segment.p_filesz > (uint64_t)status->st_size - segment.p_offset
            || segment.p_filesz % sizeof(Elf64_Dyn) != 0) return -1;
        const uint64_t count = segment.p_filesz / sizeof(Elf64_Dyn);
        for (uint64_t entry = 0; entry < count; ++entry) {
            Elf64_Dyn dynamic;
            const off_t dynamic_offset = (off_t)(segment.p_offset + entry * sizeof(dynamic));
            if (pread(fd, &dynamic, sizeof(dynamic), dynamic_offset)
                != (ssize_t)sizeof(dynamic)) return -1;
            if (dynamic.d_tag == DT_NULL) break;
            if (dynamic.d_tag == DT_PREINIT_ARRAY) preinit_address = dynamic.d_un.d_ptr;
            if (dynamic.d_tag == DT_PREINIT_ARRAYSZ) preinit_size = dynamic.d_un.d_val;
        }
    }
    if (preinit_address != 0 || preinit_size != 0) return -1;

    if (header->e_shoff == 0 || header->e_shnum == 0) return -1;
    {
        if (header->e_shentsize != sizeof(Elf64_Shdr) || header->e_shnum > 4096) return -1;
        const uint64_t section_table_size = (uint64_t)header->e_shnum * sizeof(Elf64_Shdr);
        if (header->e_shoff > (uint64_t)status->st_size
            || section_table_size > (uint64_t)status->st_size - header->e_shoff) return -1;
        for (uint16_t index = 0; index < header->e_shnum; ++index) {
            Elf64_Shdr section;
            const off_t offset = (off_t)(header->e_shoff + (uint64_t)index * sizeof(section));
            if (pread(fd, &section, sizeof(section), offset) != (ssize_t)sizeof(section)) return -1;
            if (section.sh_type != SHT_DYNSYM) continue;
            if (section.sh_entsize != sizeof(Elf64_Sym)
                || section.sh_size > UINT64_C(16777216)
                || section.sh_offset > (uint64_t)status->st_size
                || section.sh_size > (uint64_t)status->st_size - section.sh_offset) return -1;
            const uint64_t symbols = section.sh_size / sizeof(Elf64_Sym);
            for (uint64_t symbol_index = 0; symbol_index < symbols; ++symbol_index) {
                Elf64_Sym symbol;
                const off_t symbol_offset = (off_t)(section.sh_offset
                    + symbol_index * sizeof(symbol));
                if (pread(fd, &symbol, sizeof(symbol), symbol_offset)
                    != (ssize_t)sizeof(symbol)) return -1;
                if (ELF64_ST_TYPE(symbol.st_info) == STT_GNU_IFUNC) return -1;
            }
        }
    }
    return 0;
}

static int unfold_validate_dynamic_elf(const char *rootfs, const char *absolute_path) {
    const int fd = unfold_open_rootfs_file(rootfs, absolute_path);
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
#else
#error "UNFOLD sandbox supports x86-64 and AArch64 ELF"
#endif
    if (memcmp(header.e_ident, ELFMAG, SELFMAG) != 0
        || header.e_ident[EI_CLASS] != ELFCLASS64
        || header.e_ident[EI_DATA] != ELFDATA2LSB
        || header.e_ident[EI_VERSION] != EV_CURRENT
        || header.e_machine != expected_machine
        || (header.e_type != ET_EXEC && header.e_type != ET_DYN)
        || unfold_reject_early_elf_code(fd, &header, &status) != 0) {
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
        const int loader_fd = unfold_open_rootfs_file(rootfs, interpreter);
        if (loader_fd < 0) {
            close(fd);
            return -1;
        }
        struct stat loader_status;
        const int loader_valid = fstat(loader_fd, &loader_status) == 0
            && S_ISREG(loader_status.st_mode)
            && (loader_status.st_mode & (S_ISUID | S_ISGID)) == 0;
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
