/* Mesa's Venus encoder, for two calls, written out by hand.
 *
 * vn_cs_encoder_write copies val_size bytes into a buffer that was
 * zeroed, then advances by the 4-aligned size. These calls are already
 * aligned, so the advance equals the copy. A pointer is
 * vn_encode_simple_pointer: a uint64_t 0 or 1. The bytes are the oracle the
 * Ritz encoder is checked against. This file is not generated from
 * gen_venus.py and does not link Mesa.
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static void put_u32(uint8_t *buf, int *at, uint32_t v)
{
    memcpy(buf + *at, &v, 4);
    *at += 4;
}

static void put_u64(uint8_t *buf, int *at, uint64_t v)
{
    memcpy(buf + *at, &v, 8);
    *at += 8;
}

/* vkCmdDraw, command type 106. commandBuffer 0x11, 3 vertices, 1 instance. */
static int encode_draw(uint8_t *buf)
{
    memset(buf, 0, 64);
    int at = 0;
    put_u32(buf, &at, 106);
    put_u32(buf, &at, 0);
    put_u64(buf, &at, 0x11);
    put_u32(buf, &at, 3);
    put_u32(buf, &at, 1);
    put_u32(buf, &at, 0);
    put_u32(buf, &at, 0);
    return at;
}

/* vkCreateFence, command type 35. device 0x22, sType 8, fence id 0x33.
 * pAllocator is a null pointer. VkResult is not in the request. */
static int encode_fence(uint8_t *buf)
{
    memset(buf, 0, 64);
    int at = 0;
    put_u32(buf, &at, 35);
    put_u32(buf, &at, 0);
    put_u64(buf, &at, 0x22);
    put_u64(buf, &at, 1);   /* pCreateInfo */
    put_u32(buf, &at, 8);
    put_u64(buf, &at, 0);   /* pNext */
    put_u32(buf, &at, 0);
    put_u64(buf, &at, 0);   /* pAllocator */
    put_u64(buf, &at, 1);   /* pFence */
    put_u64(buf, &at, 0x33);
    return at;
}

static void dump(const char *name, const uint8_t *buf, int n)
{
    printf("%s %d\n", name, n);
    for (int i = 0; i < n; i++)
        printf("%u,", buf[i]);
    printf("\n");
}

int main(void)
{
    uint8_t buf[64];
    dump("draw", buf, encode_draw(buf));
    dump("fence", buf, encode_fence(buf));
    return 0;
}
