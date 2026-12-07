#ifndef UNFOLD_IPC_FRAME_H
#define UNFOLD_IPC_FRAME_H

#include <stddef.h>
#include <stdint.h>

#define UNFOLD_FRAME_HEADER_SIZE 15U
#define UNFOLD_FRAME_MAX_PAYLOAD (4U * 1024U * 1024U)
#define UNFOLD_FRAME_VERSION 1U

typedef struct {
    uint16_t service_id;
    const uint8_t *payload;
    uint32_t payload_len;
} unfold_frame_view;

/* Returns 0 on success, -1 for invalid input or insufficient output space. */
int unfold_frame_encode(uint16_t service_id, const uint8_t *payload,
                        uint32_t payload_len, uint8_t *output,
                        size_t output_capacity, size_t *output_len);

/* Returns 1 for a complete valid frame, 0 for incomplete input, -1 if invalid.
   consumed is set only on a complete frame. Payload points into input. */
int unfold_frame_decode(const uint8_t *input, size_t input_len,
                        size_t *consumed, unfold_frame_view *frame);

uint32_t unfold_crc32(const uint8_t *data, size_t length);

#endif
