#pragma once

#include <cstddef>
#include <cstdint>
#include <span>
#include <string>
#include <vector>

namespace unfold::gguf {

struct Tensor {
    std::string name;
    std::vector<std::uint64_t> dimensions;
    std::uint32_t ggml_type;
    std::uint64_t offset;
    std::uint64_t byte_size;
};

struct Model {
    std::uint64_t tensor_count{};
    std::uint64_t metadata_count{};
    std::uint32_t alignment{32};
    std::uint64_t data_start{};
    std::vector<Tensor> tensors;
};

/* Parses GGUF v3 metadata and tensor descriptors directly from mapped bytes.
   Tensor payloads remain in the caller's mmap; no tensor bytes are copied. */
Model parse(std::span<const std::uint8_t> mapped);

class MappedFile {
public:
    explicit MappedFile(const std::string& path);
    ~MappedFile();
    MappedFile(const MappedFile&) = delete;
    MappedFile& operator=(const MappedFile&) = delete;
    MappedFile(MappedFile&& other) noexcept;
    MappedFile& operator=(MappedFile&& other) noexcept;

    std::span<const std::uint8_t> bytes() const noexcept;
    std::size_t size() const noexcept;

private:
    int fd_{-1};
    const std::uint8_t* data_{nullptr};
    std::size_t size_{0};
};

} // namespace unfold::gguf
