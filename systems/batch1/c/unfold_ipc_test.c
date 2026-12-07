#include "../include/unfold_ipc.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    const uint8_t standard_crc_input[] = "123456789";
    const uint32_t standard_crc = ~unfold_ipc_crc32_update(
        UINT32_C(0xFFFFFFFF), standard_crc_input, sizeof(standard_crc_input) - 1);
    assert(standard_crc == UINT32_C(0xCBF43926));

    const uint8_t payload[] = {0x00, 0x7f, 0x80, 0xff, 0x55};
    uint8_t frame[UNFOLD_IPC_HEADER_SIZE + sizeof(payload)];
    size_t written = 0;
    assert(unfold_ipc_encode(frame, sizeof(frame), 4, payload, sizeof(payload), &written) == 0);
    assert(written == sizeof(frame));
    assert(unfold_ipc_read_be32(frame) == UNFOLD_IPC_MAGIC);
    assert(frame[4] == UNFOLD_IPC_VERSION);

    struct unfold_ipc_view view = {0};
    assert(unfold_ipc_decode(frame, written, &view) == 0);
    assert(view.service_id == 4);
    assert(view.payload_len == sizeof(payload));
    assert(memcmp(view.payload, payload, sizeof(payload)) == 0);

    frame[written - 1] ^= 1;
    assert(unfold_ipc_decode(frame, written, &view) != 0);
    assert(unfold_ipc_decode(frame, written - 1, &view) != 0);
    assert(unfold_ipc_encode(frame, sizeof(frame), 0, payload, sizeof(payload), &written) != 0);

    puts("UNFOLD IPC v1 C codec known-answer checks passed");
    return 0;
}
