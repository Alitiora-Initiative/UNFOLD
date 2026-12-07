#ifndef UNFOLD_IPC_V1_H
#define UNFOLD_IPC_V1_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define UNFOLD_IPC_MAGIC UINT32_C(0x554E464C)
#define UNFOLD_IPC_VERSION UINT8_C(1)
#define UNFOLD_IPC_HEADER_SIZE ((size_t)15)
#define UNFOLD_IPC_MAX_PAYLOAD UINT32_C(16777216)

struct unfold_ipc_view {
    uint16_t service_id;
    uint32_t payload_len;
    const uint8_t *payload;
};

static inline uint16_t unfold_ipc_read_be16(const uint8_t *p) {
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

static inline uint32_t unfold_ipc_read_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static inline void unfold_ipc_write_be16(uint8_t *p, uint16_t value) {
    p[0] = (uint8_t)(value >> 8);
    p[1] = (uint8_t)value;
}

static inline void unfold_ipc_write_be32(uint8_t *p, uint32_t value) {
    p[0] = (uint8_t)(value >> 24);
    p[1] = (uint8_t)(value >> 16);
    p[2] = (uint8_t)(value >> 8);
    p[3] = (uint8_t)value;
}

static inline uint32_t unfold_ipc_crc32_update(uint32_t crc,
                                                const uint8_t *data,
                                                size_t length) {
    for (size_t i = 0; i < length; ++i) {
        crc ^= data[i];
        for (unsigned bit = 0; bit < 8; ++bit) {
            const uint32_t mask = (uint32_t)-(int32_t)(crc & 1U);
            crc = (crc >> 1) ^ (UINT32_C(0xEDB88320) & mask);
        }
    }
    return crc;
}

static inline uint32_t unfold_ipc_crc32(const uint8_t *header_prefix,
                                        const uint8_t *payload,
                                        size_t payload_len) {
    uint32_t crc = unfold_ipc_crc32_update(UINT32_C(0xFFFFFFFF),
                                           header_prefix, 11);
    crc = unfold_ipc_crc32_update(crc, payload, payload_len);
    return ~crc;
}

/* Encodes one complete frame. Returns 0 on success, -1 on invalid input. */
static inline int unfold_ipc_encode(uint8_t *output, size_t output_capacity,
                                    uint16_t service_id, const uint8_t *payload,
                                    uint32_t payload_len, size_t *written) {
    if (output == NULL || written == NULL || service_id == 0 ||
        payload_len > UNFOLD_IPC_MAX_PAYLOAD ||
        (payload_len != 0 && payload == NULL) ||
        output_capacity < UNFOLD_IPC_HEADER_SIZE + (size_t)payload_len) {
        return -1;
    }
    unfold_ipc_write_be32(output, UNFOLD_IPC_MAGIC);
    output[4] = UNFOLD_IPC_VERSION;
    unfold_ipc_write_be16(output + 5, service_id);
    unfold_ipc_write_be32(output + 7, payload_len);
    if (payload_len != 0) {
        memcpy(output + UNFOLD_IPC_HEADER_SIZE, payload, payload_len);
    }
    const uint32_t crc = unfold_ipc_crc32(output, output + UNFOLD_IPC_HEADER_SIZE,
                                          payload_len);
    unfold_ipc_write_be32(output + 11, crc);
    *written = UNFOLD_IPC_HEADER_SIZE + (size_t)payload_len;
    return 0;
}

/* Validates one frame; trailing bytes are rejected rather than silently ignored. */
static inline int unfold_ipc_decode(const uint8_t *frame, size_t frame_len,
                                    struct unfold_ipc_view *view) {
    if (frame == NULL || view == NULL || frame_len < UNFOLD_IPC_HEADER_SIZE ||
        unfold_ipc_read_be32(frame) != UNFOLD_IPC_MAGIC ||
        frame[4] != UNFOLD_IPC_VERSION) {
        return -1;
    }
    const uint16_t service_id = unfold_ipc_read_be16(frame + 5);
    const uint32_t payload_len = unfold_ipc_read_be32(frame + 7);
    if (service_id == 0 || payload_len > UNFOLD_IPC_MAX_PAYLOAD ||
        frame_len != UNFOLD_IPC_HEADER_SIZE + (size_t)payload_len) {
        return -1;
    }
    const uint32_t expected = unfold_ipc_read_be32(frame + 11);
    const uint32_t actual = unfold_ipc_crc32(frame,
        frame + UNFOLD_IPC_HEADER_SIZE, payload_len);
    if (expected != actual) {
        return -1;
    }
    view->service_id = service_id;
    view->payload_len = payload_len;
    view->payload = frame + UNFOLD_IPC_HEADER_SIZE;
    return 0;
}

#endif
