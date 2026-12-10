#include <cerrno>
#include <cstddef>
#include <bit>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string_view>
#include <type_traits>
#include <utility>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

namespace {
constexpr std::uint32_t kMagic = 0x46554747U;
constexpr std::uint32_t kVersion = 3;
constexpr std::uint64_t kMaxItems = 1'000'000;
constexpr std::uint64_t kMaxString = 16ULL * 1024 * 1024;

class Mapping {
public:
    explicit Mapping(const char *path) {
        fd_ = ::open(path, O_RDONLY | O_CLOEXEC);
        if (fd_ < 0) throw std::runtime_error("open failed: " + std::string(std::strerror(errno)));
        struct stat st {};
        if (::fstat(fd_, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size <= 0 ||
            static_cast<std::uint64_t>(st.st_size) > std::numeric_limits<std::size_t>::max()) {
            ::close(fd_);
            fd_ = -1;
            throw std::runtime_error("input must be a nonempty regular file addressable by this process");
        }
        size_ = static_cast<std::size_t>(st.st_size);
        data_ = static_cast<const std::byte *>(::mmap(nullptr, size_, PROT_READ, MAP_PRIVATE, fd_, 0));
        if (data_ == MAP_FAILED) {
            data_ = nullptr;
            ::close(fd_);
            fd_ = -1;
            throw std::runtime_error("mmap failed");
        }
    }
    ~Mapping() {
        if (data_) ::munmap(const_cast<std::byte *>(data_), size_);
        if (fd_ >= 0) ::close(fd_);
    }
    Mapping(const Mapping &) = delete;
    Mapping &operator=(const Mapping &) = delete;
    const std::byte *data() const { return data_; }
    std::size_t size() const { return size_; }
private:
    int fd_ = -1;
    const std::byte *data_ = nullptr;
    std::size_t size_ = 0;
};

class Cursor {
public:
    Cursor(const std::byte *data, std::size_t size) : data_(data), size_(size) {}
    std::size_t position() const { return pos_; }
    std::size_t remaining() const { return size_ - pos_; }
    template<class T> T integer() {
        static_assert(std::is_integral_v<T>);
        require(sizeof(T));
        using U = std::make_unsigned_t<T>;
        U result = 0;
        for (std::size_t i = 0; i < sizeof(T); ++i) {
            result |= static_cast<U>(std::to_integer<unsigned char>(data_[pos_ + i])) << (i * 8);
        }
        pos_ += sizeof(T);
        return static_cast<T>(result);
    }
    std::string_view string() {
        const auto length = integer<std::uint64_t>();
        if (length > kMaxString || length > remaining()) throw std::runtime_error("invalid GGUF string length");
        const auto *start = reinterpret_cast<const char *>(data_ + pos_);
        pos_ += static_cast<std::size_t>(length);
        return {start, static_cast<std::size_t>(length)};
    }
    void skip(std::uint64_t amount) {
        if (amount > remaining()) throw std::runtime_error("truncated GGUF value");
        pos_ += static_cast<std::size_t>(amount);
    }
    void require(std::size_t amount) const {
        if (amount > remaining()) throw std::runtime_error("truncated GGUF file");
    }
private:
    const std::byte *data_;
    std::size_t size_;
    std::size_t pos_ = 0;
};

struct Tensor {
    std::string_view name;
    std::vector<std::uint64_t> dimensions;
    std::uint32_t type;
    std::uint64_t offset;
};

void skip_value(Cursor &cursor, std::uint32_t type, unsigned depth = 0) {
    if (depth > 4) throw std::runtime_error("GGUF metadata array nesting exceeds limit");
    switch (type) {
    case 0: case 1: case 7: cursor.skip(1); return;
    case 2: case 3: cursor.skip(2); return;
    case 4: case 5: case 6: cursor.skip(4); return;
    case 10: case 11: case 12: cursor.skip(8); return;
    case 8: (void)cursor.string(); return;
    case 9: {
        const auto element_type = cursor.integer<std::uint32_t>();
        const auto count = cursor.integer<std::uint64_t>();
        if (count > kMaxItems) throw std::runtime_error("GGUF metadata array exceeds item limit");
        for (std::uint64_t i = 0; i < count; ++i) skip_value(cursor, element_type, depth + 1);
        return;
    }
    default: throw std::runtime_error("unknown GGUF metadata value type");
    }
}

std::uint64_t align_up(std::uint64_t value, std::uint64_t alignment) {
    if (alignment == 0 || (alignment & (alignment - 1)) != 0)
        throw std::runtime_error("GGUF alignment must be a power of two");
    if (value > std::numeric_limits<std::uint64_t>::max() - (alignment - 1))
        throw std::runtime_error("GGUF alignment overflow");
    return (value + alignment - 1) & ~(alignment - 1);
}

std::uint32_t parse_metadata(Cursor &cursor, std::uint64_t count) {
    if (count > kMaxItems) throw std::runtime_error("metadata count exceeds limit");
    std::uint32_t alignment = 32;
    for (std::uint64_t i = 0; i < count; ++i) {
        const auto key = cursor.string();
        const auto type = cursor.integer<std::uint32_t>();
        if (key == "general.alignment" && type == 4) {
            alignment = cursor.integer<std::uint32_t>();
        } else {
            skip_value(cursor, type);
        }
    }
    return alignment;
}

std::vector<Tensor> parse_tensors(Cursor &cursor, std::uint64_t count) {
    if (count > kMaxItems) throw std::runtime_error("tensor count exceeds limit");
    std::vector<Tensor> tensors;
    tensors.reserve(static_cast<std::size_t>(count));
    for (std::uint64_t i = 0; i < count; ++i) {
        Tensor tensor{};
        tensor.name = cursor.string();
        const auto dimensions = cursor.integer<std::uint32_t>();
        if (dimensions == 0 || dimensions > 4)
            throw std::runtime_error("unsupported GGUF tensor dimension count");
        tensor.dimensions.reserve(dimensions);
        for (std::uint32_t d = 0; d < dimensions; ++d) {
            const auto size = cursor.integer<std::uint64_t>();
            if (size == 0) throw std::runtime_error("zero-sized GGUF tensor dimension");
            tensor.dimensions.push_back(size);
        }
        tensor.type = cursor.integer<std::uint32_t>();
        tensor.offset = cursor.integer<std::uint64_t>();
        tensors.push_back(std::move(tensor));
    }
    return tensors;
}

void inspect(const Mapping &mapping) {
    Cursor cursor(mapping.data(), mapping.size());
    if (cursor.integer<std::uint32_t>() != kMagic)
        throw std::runtime_error("invalid GGUF magic; expected GGUF");
    if (cursor.integer<std::uint32_t>() != kVersion)
        throw std::runtime_error("only GGUF version 3 is accepted");
    const auto tensor_count = cursor.integer<std::uint64_t>();
    const auto metadata_count = cursor.integer<std::uint64_t>();
    if (tensor_count > kMaxItems || metadata_count > kMaxItems)
        throw std::runtime_error("GGUF header count exceeds limit");
    const auto alignment = parse_metadata(cursor, metadata_count);
    if (alignment == 0 || (alignment & (alignment - 1)) != 0 || alignment > 4096)
        throw std::runtime_error("invalid GGUF general.alignment value");
    const auto tensors = parse_tensors(cursor, tensor_count);
    const auto data_start = align_up(cursor.position(), alignment);
    if (data_start > mapping.size())
        throw std::runtime_error("GGUF tensor-data alignment exceeds file length");
    const auto data_size = mapping.size() - static_cast<std::size_t>(data_start);
    for (const auto &tensor : tensors) {
        if (tensor.offset % alignment != 0 || tensor.offset >= data_size)
            throw std::runtime_error("GGUF tensor offset is unaligned or outside mapped tensor data");
    }
    std::cout << "GGUF v3 mapped_bytes=" << mapping.size() << " metadata=" << metadata_count
              << " tensors=" << tensor_count << " alignment=" << alignment
              << " data_offset=" << data_start << '\n';
    for (const auto &tensor : tensors) {
        std::cout << "tensor " << tensor.name << " type=" << tensor.type << " shape=";
        for (std::size_t i = 0; i < tensor.dimensions.size(); ++i)
            std::cout << (i ? "x" : "") << tensor.dimensions[i];
        std::cout << " file_offset=" << (data_start + tensor.offset) << " mapped_view=yes\n";
    }
}
}

int main(int argc, char **argv) {
    if (argc != 2) {
        std::cerr << "usage: gguf-mmap-loader MODEL.gguf\n";
        return 64;
    }
    try {
        Mapping mapping(argv[1]);
        inspect(mapping);
        return 0;
    } catch (const std::exception &error) {
        std::cerr << "GGUF rejected: " << error.what() << '\n';
        return 1;
    }
}
