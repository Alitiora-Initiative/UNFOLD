#include "gguf.hpp"

#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

void u32(std::vector<std::uint8_t>& out, std::uint32_t value) {
    for (unsigned i = 0; i < 4U; ++i) out.push_back(static_cast<std::uint8_t>(value >> (8U * i)));
}
void u64(std::vector<std::uint8_t>& out, std::uint64_t value) {
    for (unsigned i = 0; i < 8U; ++i) out.push_back(static_cast<std::uint8_t>(value >> (8U * i)));
}
void text(std::vector<std::uint8_t>& out, const std::string& value) {
    u64(out, value.size());
    out.insert(out.end(), value.begin(), value.end());
}

std::vector<std::uint8_t> valid_model() {
    std::vector<std::uint8_t> out{'G', 'G', 'U', 'F'};
    u32(out, 3U);
    u64(out, 1U);
    u64(out, 1U);
    text(out, "general.alignment");
    u32(out, 4U);
    u32(out, 32U);
    text(out, "weight");
    u32(out, 1U);
    u64(out, 4U);
    u32(out, 0U);
    u64(out, 0U);
    while (out.size() % 32U != 0U) out.push_back(0U);
    out.resize(out.size() + 16U, 0U);
    return out;
}

} // namespace

int main() {
    auto bytes = valid_model();
    const auto parsed = unfold::gguf::parse(bytes);
    if (parsed.tensor_count != 1U || parsed.tensors.size() != 1U ||
        parsed.tensors[0].name != "weight" || parsed.tensors[0].byte_size != 16U ||
        parsed.data_start % 32U != 0U) {
        throw std::runtime_error("valid GGUF v3 fixture was not parsed correctly");
    }
    bytes[0] = 0U;
    try {
        (void)unfold::gguf::parse(bytes);
    } catch (const std::runtime_error&) {
        return 0;
    }
    throw std::runtime_error("invalid GGUF magic was accepted");
}
