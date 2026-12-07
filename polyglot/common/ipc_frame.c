#include "ipc_frame.h"

#include <limits.h>
#include <string.h>

static uint32_t read_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static uint16_t read_be16(const uint8_t *p) {
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

static void write_be16(uint8_t *p, uint16_t value) {
    p[0] = (uint8_t)(value >> 8);
    p[1] = (uint8_t)value;
}

static void write_be32(uint8_t *p, uint32_t value) {
    p[0] = (uint8_t)(value >> 24);
    p[1] = (uint8_t)(value >> 16);
    p[2] = (uint8_t)(value >> 8);
    p[3] = (uint8_t)value;
}

uint32_t unfold_crc32(const uint8_t *data, size_t length) {
    uint32_t crc = UINT32_C(0xffffffff);
    size_t i;
    unsigned bit;
    for (i = 0; i < length; ++i) {
        crc ^= data[i];
        for (bit = 0; bit < 8U; ++bit) {
            uint32_t mask = (uint32_t)-(int32_t)(crc & 1U);
            crc = (crc >> 1) ^ (UINT32_C(0xedb88320) & mask);
        }
    }
    return crc ^ UINT32_C(0xffffffff);
}

int unfold_frame_encode(uint16_t service_id, const uint8_t *payload,
                        uint32_t payload_len, uint8_t *output,
                        size_t output_capacity, size_t *output_len) {
    size_t required;
    if (output == NULL || output_len == NULL ||
        (payload_len != 0U && payload == NULL) ||
        payload_len > UNFOLD_FRAME_MAX_PAYLOAD) {
        return -1;
    }
    required = UNFOLD_FRAME_HEADER_SIZE + (size_t)payload_len;
    if (output_capacity < required) {
        return -1;
    }
    output[0] = (uint8_t)'U';
    output[1] = (uint8_t)'N';
    output[2] = (uint8_t)'F';
    output[3] = (uint8_t)'L';
    output[4] = UNFOLD_FRAME_VERSION;
    write_be16(output + 5U, service_id);
    write_be32(output + 7U, payload_len);
    if (payload_len != 0U) {
        memcpy(output + UNFOLD_FRAME_HEADER_SIZE, payload, payload_len);
    }
    write_be32(output + 11U,
               unfold_crc32(output + UNFOLD_FRAME_HEADER_SIZE, payload_len));
    *output_len = required;
    return 0;
}

int unfold_frame_decode(const uint8_t *input, size_t input_len,
                        size_t *consumed, unfold_frame_view *frame) {
    uint32_t payload_len;
    size_t total;
    if (input == NULL || consumed == NULL || frame == NULL) {
        return -1;
    }
    if (input_len < UNFOLD_FRAME_HEADER_SIZE) {
        return 0;
    }
    if (input[0] != (uint8_t)'U' || input[1] != (uint8_t)'N' ||
        input[2] != (uint8_t)'F' || input[3] != (uint8_t)'L' ||
        input[4] != UNFOLD_FRAME_VERSION) {
        return -1;
    }
    payload_len = read_be32(input + 7U);
    if (payload_len > UNFOLD_FRAME_MAX_PAYLOAD) {
        return -1;
    }
    total = UNFOLD_FRAME_HEADER_SIZE + (size_t)payload_len;
    if (input_len < total) {
        return 0;
    }
    if (read_be32(input + 11U) !=
        unfold_crc32(input + UNFOLD_FRAME_HEADER_SIZE, payload_len)) {
        return -1;
    }
    frame->service_id = read_be16(input + 5U);
    frame->payload = input + UNFOLD_FRAME_HEADER_SIZE;
    frame->payload_len = payload_len;
    *consumed = total;
    return 1;
}
