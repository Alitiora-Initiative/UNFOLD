#pragma once

#include <algorithm>
#include <cstddef>
#include <cstring>
#include <cstdint>
#include <limits>
#include <set>
#include <span>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace unfold::gguf {
constexpr std::uint64_t max_items = 1'000'000;
constexpr std::uint64_t max_string = 1'048'576;

struct Tensor {
    std::string name;
    std::vector<std::uint64_t> dimensions;
    std::uint32_t type{};
    std::uint64_t relative_offset{};
    std::uint64_t byte_size{};
};

struct Model {
    std::uint32_t version{};
    std::uint64_t metadata_count{};
    std::uint64_t alignment{32};
    std::uint64_t data_offset{};
    std::vector<Tensor> tensors;
};

class Reader {
public:
    explicit Reader(std::span<const std::byte> bytes) : bytes_(bytes) {}

    std::uint8_t u8() { return static_cast<std::uint8_t>(take(1)[0]); }
    std::uint32_t u32() {
        auto b = take(4);
        return static_cast<std::uint32_t>(b[0]) |
            (static_cast<std::uint32_t>(b[1]) << 8) |
            (static_cast<std::uint32_t>(b[2]) << 16) |
            (static_cast<std::uint32_t>(b[3]) << 24);
    }
    std::uint64_t u64() {
        auto b = take(8);
        std::uint64_t value = 0;
        for (unsigned i = 0; i < 8; ++i) value |= static_cast<std::uint64_t>(b[i]) << (8U * i);
        return value;
    }
    std::string string() {
        const auto length = u64();
        if (length > max_string || length > remaining()) throw std::runtime_error("GGUF string length is invalid");
        auto value = take(static_cast<std::size_t>(length));
        return std::string(reinterpret_cast<const char *>(value.data()), value.size());
    }
    void skip_value(std::uint32_t type, unsigned depth = 0) {
        if (depth > 8) throw std::runtime_error("GGUF metadata array nesting exceeds eight");
        switch (type) {
        case 0: case 1: case 7: take(1); break;
        case 2: case 3: take(2); break;
        case 4: case 5: case 6: take(4); break;
        case 8: (void)string(); break;
        case 9: {
            const auto element_type = u32();
            const auto count = u64();
            if (count > max_items) throw std::runtime_error("GGUF metadata array exceeds item limit");
            for (std::uint64_t i = 0; i < count; ++i) skip_value(element_type, depth + 1);
            break;
        }
        case 10: case 11: case 12: take(8); break;
        default: throw std::runtime_error("GGUF metadata value type is unsupported");
        }
    }
    std::size_t position() const { return offset_; }
    std::size_t remaining() const { return bytes_.size() - offset_; }

private:
    std::span<const std::byte> take(std::size_t count) {
        if (count > remaining()) throw std::runtime_error("GGUF file is truncated");
        auto result = bytes_.subspan(offset_, count);
        offset_ += count;
        return result;
    }
    std::span<const std::byte> bytes_;
    std::size_t offset_{};
};

struct QuantBlock { std::uint32_t elements; std::uint32_t bytes; };

inline QuantBlock block_layout(std::uint32_t type) {
    switch (type) {
    case 0: return {1, 4};
    case 1: case 30: return {1, 2};
    case 2: return {32, 18};
    case 3: return {32, 20};
    case 6: return {32, 22};
    case 7: return {32, 24};
    case 8: return {32, 34};
    case 10: return {256, 84};
    case 11: return {256, 110};
    case 12: return {256, 144};
    case 13: return {256, 176};
    case 14: return {256, 210};
    case 15: return {256, 292};
    case 16: return {256, 66};
    case 17: return {256, 74};
    case 18: return {256, 98};
    case 19: return {256, 50};
    case 20: return {32, 18};
    case 21: return {256, 110};
    case 22: return {256, 82};
    case 23: return {256, 136};
    default: throw std::runtime_error("GGUF tensor quantization type is not in the reviewed decoder set");
    }
}

inline std::uint64_t tensor_size(const Tensor &tensor) {
    std::uint64_t elements = 1;
    for (const auto dimension : tensor.dimensions) {
        if (dimension == 0 || elements > std::numeric_limits<std::uint64_t>::max() / dimension)
            throw std::runtime_error("GGUF tensor dimensions overflow");
        elements *= dimension;
    }
    const auto block = block_layout(tensor.type);
    if (tensor.dimensions.front() % block.elements != 0 || elements % block.elements != 0)
        throw std::runtime_error("GGUF tensor element count is not divisible by quantization block size");
    const auto blocks = elements / block.elements;
    if (blocks > std::numeric_limits<std::uint64_t>::max() / block.bytes)
        throw std::runtime_error("GGUF tensor byte size overflows");
    return blocks * block.bytes;
}

inline std::uint64_t align_up(std::uint64_t value, std::uint64_t alignment) {
    if (alignment == 0 || (alignment & (alignment - 1)) != 0)
        throw std::runtime_error("GGUF alignment must be a power of two");
    if (value > std::numeric_limits<std::uint64_t>::max() - (alignment - 1))
        throw std::runtime_error("GGUF data alignment overflows");
    return (value + alignment - 1) & ~(alignment - 1);
}

inline Model parse(std::span<const std::byte> bytes) {
    if (bytes.size() < 24 || std::memcmp(bytes.data(), "GGUF", 4) != 0)
        throw std::runtime_error("GGUF magic header is invalid");
    Reader reader(bytes.subspan(4));
    Model model;
    model.version = reader.u32();
    if (model.version != 3) throw std::runtime_error("only GGUF version 3 is supported");
    const auto tensor_count = reader.u64();
    model.metadata_count = reader.u64();
    if (tensor_count > max_items || model.metadata_count > max_items)
        throw std::runtime_error("GGUF item count exceeds configured limit");

    std::set<std::string> metadata_keys;
    for (std::uint64_t i = 0; i < model.metadata_count; ++i) {
        auto key = reader.string();
        if (!metadata_keys.insert(key).second) throw std::runtime_error("GGUF metadata key is duplicated");
        const auto type = reader.u32();
        if (key == "general.alignment") {
            if (type != 4) throw std::runtime_error("GGUF general.alignment must be UINT32");
            model.alignment = reader.u32();
        } else {
            reader.skip_value(type);
        }
    }

    std::set<std::string> tensor_names;
    model.tensors.reserve(static_cast<std::size_t>(tensor_count));
    for (std::uint64_t i = 0; i < tensor_count; ++i) {
        Tensor tensor;
        tensor.name = reader.string();
        if (tensor.name.empty() || !tensor_names.insert(tensor.name).second)
            throw std::runtime_error("GGUF tensor name is empty or duplicated");
        const auto dimensions = reader.u32();
        if (dimensions == 0 || dimensions > 4)
            throw std::runtime_error("GGUF tensor rank must be between one and four");
        for (std::uint32_t dim = 0; dim < dimensions; ++dim) tensor.dimensions.push_back(reader.u64());
        tensor.type = reader.u32();
        tensor.relative_offset = reader.u64();
        tensor.byte_size = tensor_size(tensor);
        model.tensors.push_back(std::move(tensor));
    }

    const auto raw_data_offset = reader.position() + 4;
    model.data_offset = align_up(raw_data_offset, model.alignment);
    if (model.data_offset > bytes.size()) throw std::runtime_error("GGUF tensor data section is missing");
    std::vector<std::pair<std::uint64_t, std::uint64_t>> ranges;
    ranges.reserve(model.tensors.size());
    for (const auto &tensor : model.tensors) {
        if (tensor.relative_offset % model.alignment != 0)
            throw std::runtime_error("GGUF tensor offset violates data alignment");
        if (tensor.relative_offset > bytes.size() - model.data_offset
            || tensor.byte_size > bytes.size() - model.data_offset - tensor.relative_offset)
            throw std::runtime_error("GGUF tensor descriptor points outside the mapped file");
        ranges.emplace_back(tensor.relative_offset, tensor.relative_offset + tensor.byte_size);
    }
    std::sort(ranges.begin(), ranges.end());
    for (std::size_t i = 1; i < ranges.size(); ++i) {
        if (ranges[i].first < ranges[i - 1].second)
            throw std::runtime_error("GGUF tensor data ranges overlap");
    }
    return model;
}
} // namespace unfold::gguf
