#include "gguf_parser.hpp"
#include "unfold_ipc.h"

#include <cassert>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <fstream>
#include <cstring>
#include <vector>

static void append_u32(std::vector<std::byte> &data, std::uint32_t value) {
    for (unsigned i = 0; i < 4; ++i) data.push_back(static_cast<std::byte>((value >> (8U * i)) & 0xff));
}
static void append_u64(std::vector<std::byte> &data, std::uint64_t value) {
    for (unsigned i = 0; i < 8; ++i) data.push_back(static_cast<std::byte>((value >> (8U * i)) & 0xff));
}
static void append_string(std::vector<std::byte> &data, const std::string &value) {
    append_u64(data, value.size());
    for (unsigned char byte : value) data.push_back(static_cast<std::byte>(byte));
}
static std::vector<std::byte> valid_model() {
    std::vector<std::byte> data;
    for (char byte : std::string("GGUF")) data.push_back(static_cast<std::byte>(byte));
    append_u32(data, 3);
    append_u64(data, 1);
    append_u64(data, 1);
    append_string(data, "general.alignment");
    append_u32(data, 4);
    append_u32(data, 32);
    append_string(data, "embedding.weight");
    append_u32(data, 1);
    append_u64(data, 32);
    append_u32(data, 2);
    append_u64(data, 0);
    while (data.size() < 128) data.push_back(std::byte{0});
    for (unsigned i = 0; i < 18; ++i) data.push_back(static_cast<std::byte>(i));
    return data;
}

int main(int argc, char **argv) {
    if (argc > 2) return 64;
    const std::uint8_t payload[] = {0x10, 0x20, 0x30};
    std::uint8_t frame[UNFOLD_IPC_HEADER_SIZE + sizeof(payload)]{};
    std::size_t written = 0;
    struct unfold_ipc_view view{};
    assert(unfold_ipc_encode(frame, sizeof(frame), 3, payload, sizeof(payload), &written) == 0);
    assert(unfold_ipc_decode(frame, written, &view) == 0);
    assert(view.service_id == 3 && view.payload_len == sizeof(payload));
    assert(std::memcmp(view.payload, payload, sizeof(payload)) == 0);

    auto bytes = valid_model();
    if (argc == 2) {
        std::ofstream output(argv[1], std::ios::binary | std::ios::trunc);
        if (!output) return 65;
        output.write(reinterpret_cast<const char *>(bytes.data()),
                     static_cast<std::streamsize>(bytes.size()));
        output.close();
        if (!output) return 65;
    }
    const auto model = unfold::gguf::parse(bytes);
    assert(model.version == 3);
    assert(model.metadata_count == 1);
    assert(model.alignment == 32);
    assert(model.tensors.size() == 1);
    assert(model.tensors[0].name == "embedding.weight");
    assert(model.tensors[0].byte_size == 18);

    bytes[0] = std::byte{'X'};
    bool rejected = false;
    try { (void)unfold::gguf::parse(bytes); }
    catch (const std::runtime_error &) { rejected = true; }
    assert(rejected);

    auto truncated = valid_model();
    truncated.resize(truncated.size() - 1);
    rejected = false;
    try { (void)unfold::gguf::parse(truncated); }
    catch (const std::runtime_error &) { rejected = true; }
    assert(rejected);

    std::cout << "GGUF parser known-answer checks passed\n";
    return 0;
}
