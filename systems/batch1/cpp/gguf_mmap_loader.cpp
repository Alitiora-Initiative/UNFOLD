#include "gguf_parser.hpp"

#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <iostream>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

class MappedFile {
public:
    explicit MappedFile(const char *path) {
        fd_ = ::open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (fd_ < 0) throw std::runtime_error("open failed: " + std::string(std::strerror(errno)));
        struct stat status {};
        if (::fstat(fd_, &status) != 0 || !S_ISREG(status.st_mode) || status.st_size < 24
            || static_cast<std::uint64_t>(status.st_size) > (UINT64_C(1) << 40)) {
            ::close(fd_);
            fd_ = -1;
            throw std::runtime_error("model path is not a regular GGUF file within the 1 TiB cap");
        }
        size_ = static_cast<std::size_t>(status.st_size);
        mapping_ = ::mmap(nullptr, size_, PROT_READ, MAP_PRIVATE, fd_, 0);
        if (mapping_ == MAP_FAILED) {
            mapping_ = nullptr;
            ::close(fd_);
            fd_ = -1;
            throw std::runtime_error("mmap failed: " + std::string(std::strerror(errno)));
        }
    }

    MappedFile(const MappedFile &) = delete;
    MappedFile &operator=(const MappedFile &) = delete;
    ~MappedFile() {
        if (mapping_ != nullptr) ::munmap(mapping_, size_);
        if (fd_ >= 0) ::close(fd_);
    }

    std::span<const std::byte> bytes() const {
        return {static_cast<const std::byte *>(mapping_), size_};
    }

private:
    int fd_{-1};
    void *mapping_{nullptr};
    std::size_t size_{};
};

int main(int argc, char **argv) {
    if (argc != 3 || std::string(argv[1]) != "--inspect") {
        std::cerr << "usage: gguf-mmap-loader --inspect MODEL.gguf\n";
        return 64;
    }
    try {
        MappedFile file(argv[2]);
        const auto model = unfold::gguf::parse(file.bytes());
        std::cout << "GGUF version: " << model.version << "\n"
                  << "Tensor count: " << model.tensors.size() << "\n"
                  << "Metadata count: " << model.metadata_count << "\n"
                  << "Alignment: " << model.alignment << "\n"
                  << "Mapped data offset: " << model.data_offset << "\n";
        for (const auto &tensor : model.tensors) {
            std::cout << tensor.name << " type=" << tensor.type << " dimensions=";
            for (std::size_t i = 0; i < tensor.dimensions.size(); ++i) {
                if (i != 0) std::cout << "x";
                std::cout << tensor.dimensions[i];
            }
            std::cout << " file_offset=" << model.data_offset + tensor.relative_offset
                      << " bytes=" << tensor.byte_size << "\n";
        }
        return 0;
    } catch (const std::exception &error) {
        std::cerr << "GGUF rejected: " << error.what() << "\n";
        return 2;
    }
}
