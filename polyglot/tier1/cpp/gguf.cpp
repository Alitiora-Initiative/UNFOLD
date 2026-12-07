#include "gguf.hpp"

#include <algorithm>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <limits>
#include <stdexcept>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace unfold::gguf {
namespace {

class Reader {
public:
    explicit Reader(std::span<const std::uint8_t> bytes) : bytes_(bytes) {}

    template <typename T> T little() {
        static_assert(std::is_integral_v<T>);
        require(sizeof(T));
        using U = std::make_unsigned_t<T>;
        U value = 0;
        for (std::size_t i = 0; i < sizeof(T); ++i) {
            value |= static_cast<U>(bytes_[position_ + i]) << (i * 8U);
        }
        position_ += sizeof(T);
        return static_cast<T>(value);
    }

    std::string string() {
        const auto length = little<std::uint64_t>();
        if (length > 1'048'576U) throw std::runtime_error("GGUF string exceeds 1 MiB");
        require(static_cast<std::size_t>(length));
        const auto* first = reinterpret_cast<const char*>(bytes_.data() + position_);
        std::string value(first, static_cast<std::size_t>(length));
        if (value.find('\0') != std::string::npos) throw std::runtime_error("GGUF string contains NUL");
        position_ += static_cast<std::size_t>(length);
        return value;
    }

    void skip(std::size_t count) { require(count); position_ += count; }
    std::size_t position() const noexcept { return position_; }
    void position(std::size_t value) {
        if (value > bytes_.size()) throw std::runtime_error("GGUF cursor exceeds file");
        position_ = value;
    }
    std::size_t size() const noexcept { return bytes_.size(); }

private:
    void require(std::size_t count) const {
        if (count > bytes_.size() - position_) throw std::runtime_error("truncated GGUF file");
    }
    std::span<const std::uint8_t> bytes_;
    std::size_t position_{0};
};

std::pair<std::uint64_t, std::uint64_t> block_layout(std::uint32_t type) {
    switch (type) {
    case 0: return {1, 4};       // F32
    case 1: return {1, 2};       // F16
    case 2: return {32, 18};     // Q4_0
    case 3: return {32, 20};     // Q4_1
    case 6: return {32, 22};     // Q5_0
    case 7: return {32, 24};     // Q5_1
    case 8: return {32, 34};     // Q8_0
    case 9: return {32, 36};     // Q8_1
    case 10: return {256, 84};   // Q2_K
    case 11: return {256, 110};  // Q3_K
    case 12: return {256, 144};  // Q4_K
    case 13: return {256, 176};  // Q5_K
    case 14: return {256, 210};  // Q6_K
    case 15: return {256, 292};  // Q8_K
    case 16: return {256, 66};   // IQ2_XXS
    case 17: return {256, 74};   // IQ2_XS
    case 18: return {256, 98};   // IQ3_XXS
    case 19: return {256, 50};   // IQ1_S
    case 20: return {32, 18};    // IQ4_NL
    case 21: return {256, 110};  // IQ3_S
    case 22: return {256, 82};   // IQ2_S
    case 23: return {256, 136};  // IQ4_XS
    case 24: return {1, 1};      // I8
    case 25: return {1, 2};      // I16
    case 26: return {1, 4};      // I32
    case 27: return {1, 8};      // I64
    case 28: return {1, 8};      // F64
    case 29: return {256, 56};   // IQ1_M
    case 30: return {1, 2};      // BF16
    default: throw std::runtime_error("unsupported GGML tensor type " + std::to_string(type));
    }
}

void skip_value(Reader& reader, std::uint32_t type) {
    static constexpr std::size_t widths[] = {1, 1, 2, 2, 4, 4, 4, 1, 0, 0, 8, 8, 8};
    if (type < 8U) { reader.skip(widths[type]); return; }
    if (type == 8U) { (void)reader.string(); return; }
    if (type == 9U) {
        const auto element_type = reader.little<std::uint32_t>();
        const auto count = reader.little<std::uint64_t>();
        if (element_type == 9U || element_type > 12U || count > 16'777'216U)
            throw std::runtime_error("invalid GGUF metadata array");
        for (std::uint64_t i = 0; i < count; ++i) skip_value(reader, element_type);
        return;
    }
    if (type <= 12U) { reader.skip(widths[type]); return; }
    throw std::runtime_error("unknown GGUF metadata value type");
}

std::uint64_t tensor_bytes(std::uint64_t elements, std::uint32_t type) {
    const auto [block, bytes] = block_layout(type);
    if (elements == 0U || elements % block != 0U)
        throw std::runtime_error("tensor element count does not align to GGML block size");
    const auto blocks = elements / block;
    if (blocks > std::numeric_limits<std::uint64_t>::max() / bytes)
        throw std::runtime_error("tensor byte size overflows uint64");
    return blocks * bytes;
}

std::uint64_t align_up(std::uint64_t value, std::uint32_t alignment) {
    if (value > std::numeric_limits<std::uint64_t>::max() - (alignment - 1U))
        throw std::runtime_error("GGUF alignment overflows");
    return (value + alignment - 1U) & ~static_cast<std::uint64_t>(alignment - 1U);
}

} // namespace

Model parse(std::span<const std::uint8_t> mapped) {
    Reader reader(mapped);
    if (mapped.size() < 24U || std::memcmp(mapped.data(), "GGUF", 4U) != 0)
        throw std::runtime_error("invalid GGUF magic or truncated header");
    reader.skip(4U);
    const auto version = reader.little<std::uint32_t>();
    if (version != 3U) throw std::runtime_error("only GGUF version 3 is accepted");
    Model model;
    model.tensor_count = reader.little<std::uint64_t>();
    model.metadata_count = reader.little<std::uint64_t>();
    if (model.tensor_count > 1'000'000U || model.metadata_count > 1'000'000U)
        throw std::runtime_error("GGUF descriptor count exceeds safety limit");

    for (std::uint64_t i = 0; i < model.metadata_count; ++i) {
        const auto key = reader.string();
        const auto type = reader.little<std::uint32_t>();
        if (key == "general.alignment") {
            if (type != 4U) throw std::runtime_error("general.alignment must be uint32");
            model.alignment = reader.little<std::uint32_t>();
        } else {
            skip_value(reader, type);
        }
    }
    if (model.alignment == 0U || model.alignment > 4096U ||
        (model.alignment & (model.alignment - 1U)) != 0U)
        throw std::runtime_error("GGUF alignment must be a power of two up to 4096");

    model.tensors.reserve(static_cast<std::size_t>(model.tensor_count));
    std::vector<std::pair<std::uint64_t, std::uint64_t>> ranges;
    for (std::uint64_t i = 0; i < model.tensor_count; ++i) {
        Tensor tensor;
        tensor.name = reader.string();
        if (tensor.name.empty()) throw std::runtime_error("tensor name is empty");
        const auto dimensions = reader.little<std::uint32_t>();
        if (dimensions == 0U || dimensions > 4U)
            throw std::runtime_error("tensor dimension count must be between 1 and 4");
        std::uint64_t elements = 1U;
        for (std::uint32_t d = 0; d < dimensions; ++d) {
            const auto dimension = reader.little<std::uint64_t>();
            if (dimension == 0U || elements > std::numeric_limits<std::uint64_t>::max() / dimension)
                throw std::runtime_error("invalid or overflowing tensor dimension");
            elements *= dimension;
            tensor.dimensions.push_back(dimension);
        }
        tensor.ggml_type = reader.little<std::uint32_t>();
        tensor.offset = reader.little<std::uint64_t>();
        tensor.byte_size = tensor_bytes(elements, tensor.ggml_type);
        if (tensor.offset % model.alignment != 0U)
            throw std::runtime_error("tensor offset is not aligned");
        if (tensor.offset > mapped.size()) throw std::runtime_error("tensor offset exceeds file");
        if (tensor.byte_size > mapped.size() - tensor.offset)
            throw std::runtime_error("tensor data extends beyond mapped file");
        ranges.emplace_back(tensor.offset, tensor.offset + tensor.byte_size);
        model.tensors.push_back(std::move(tensor));
    }

    model.data_start = align_up(reader.position(), model.alignment);
    if (model.data_start > mapped.size()) throw std::runtime_error("GGUF tensor data section is missing");
    for (const auto& tensor : model.tensors) {
        if (tensor.offset > mapped.size() - model.data_start ||
            tensor.byte_size > mapped.size() - model.data_start - tensor.offset)
            throw std::runtime_error("tensor descriptor points outside data section");
    }
    std::sort(ranges.begin(), ranges.end());
    for (std::size_t i = 1; i < ranges.size(); ++i) {
        if (ranges[i].first < ranges[i - 1U].second)
            throw std::runtime_error("GGUF tensor data ranges overlap");
    }
    return model;
}

MappedFile::MappedFile(const std::string& path) {
    fd_ = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd_ < 0) throw std::runtime_error("open GGUF: " + std::string(std::strerror(errno)));
    struct stat info {};
    if (::fstat(fd_, &info) != 0 || !S_ISREG(info.st_mode) || info.st_size < 24) {
        ::close(fd_); fd_ = -1;
        throw std::runtime_error("GGUF path is not a regular file or is too short");
    }
    if (static_cast<std::uintmax_t>(info.st_size) > std::numeric_limits<std::size_t>::max()) {
        ::close(fd_); fd_ = -1;
        throw std::runtime_error("GGUF file is too large for this process");
    }
    size_ = static_cast<std::size_t>(info.st_size);
    void* mapping = ::mmap(nullptr, size_, PROT_READ, MAP_PRIVATE, fd_, 0);
    if (mapping == MAP_FAILED) {
        ::close(fd_); fd_ = -1;
        throw std::runtime_error("mmap GGUF: " + std::string(std::strerror(errno)));
    }
    data_ = static_cast<const std::uint8_t*>(mapping);
}

MappedFile::~MappedFile() {
    if (data_ != nullptr) ::munmap(const_cast<std::uint8_t*>(data_), size_);
    if (fd_ >= 0) ::close(fd_);
}

MappedFile::MappedFile(MappedFile&& other) noexcept
    : fd_(other.fd_), data_(other.data_), size_(other.size_) {
    other.fd_ = -1; other.data_ = nullptr; other.size_ = 0;
}

MappedFile& MappedFile::operator=(MappedFile&& other) noexcept {
    if (this == &other) return *this;
    if (data_ != nullptr) ::munmap(const_cast<std::uint8_t*>(data_), size_);
    if (fd_ >= 0) ::close(fd_);
    fd_ = other.fd_; data_ = other.data_; size_ = other.size_;
    other.fd_ = -1; other.data_ = nullptr; other.size_ = 0;
    return *this;
}

std::span<const std::uint8_t> MappedFile::bytes() const noexcept { return {data_, size_}; }
std::size_t MappedFile::size() const noexcept { return size_; }

} // namespace unfold::gguf
