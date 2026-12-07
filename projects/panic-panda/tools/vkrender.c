/* Host Vulkan renderer for the panic-panda window.
 *
 *   vkrender render request.bin out.rgba assets_dir
 *   vkrender daemon shm_path assets_dir
 *
 * request.bin and the ivshmem window share one little-endian header. The
 * guest writes the view and render uniforms; this process copies those
 * bytes into the UBOs and executes assets/shaders/pbr2.*.spv. Pixels are
 * RGBA8 at byte 4096. A frame is finished when seq (offset 8) equals ack
 * (offset 12) and seq is not zero. The device name is 64 bytes at offset 320.
 */

#define _DEFAULT_SOURCE
#define _POSIX_C_SOURCE 200809L

#include <vulkan/vulkan.h>

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>

enum {
    OFF_MAGIC = 0,
    OFF_VERSION = 4,
    OFF_SEQ = 8,
    OFF_ACK = 12,
    OFF_WIDTH = 16,
    OFF_HEIGHT = 20,
    OFF_MVP = 32,
    OFF_RENDER = 224,
    OFF_NAME = 320,
    PIXEL_OFF = 4096,
    VIEW_BYTES = 192,
    RENDER_BYTES = 96,
    NAME_BYTES = 64,
    HEADER_COPY = 512,
    STAGING_BYTES = 8 * 1024 * 1024,
    MAX_EDGE = 2048
};

static const uint32_t MAGIC = 0x50414E44u;
static const float CLEAR_R = 0.15f;
static const float CLEAR_G = 0.15f;
static const float CLEAR_B = 0.15f;

static volatile sig_atomic_t g_stop;

static void on_stop(int sig)
{
    (void)sig;
    g_stop = 1;
}

static void die(const char *what)
{
    fprintf(stderr, "vkrender: %s\n", what);
    exit(1);
}

static void die_vk(const char *what, VkResult rc)
{
    fprintf(stderr, "vkrender: %s (%d)\n", what, (int)rc);
    exit(1);
}

static void chk(VkResult rc, const char *what)
{
    if (rc != VK_SUCCESS)
        die_vk(what, rc);
}

static uint32_t rd_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint8_t *read_all(const char *path, size_t *n)
{
    FILE *f = fopen(path, "rb");
    if (f == NULL) {
        fprintf(stderr, "vkrender: open %s: %s\n", path, strerror(errno));
        exit(1);
    }
    if (fseek(f, 0, SEEK_END) != 0)
        die("seek");
    long sz = ftell(f);
    if (sz < 0)
        die("ftell");
    if (fseek(f, 0, SEEK_SET) != 0)
        die("rewind");
    uint8_t *buf = malloc((size_t)sz + 1);
    if (buf == NULL)
        die("out of memory");
    size_t got = fread(buf, 1, (size_t)sz, f);
    fclose(f);
    if (got != (size_t)sz)
        die("short read");
    buf[sz] = 0;
    *n = (size_t)sz;
    return buf;
}

static void join_path(char *dst, size_t n, const char *root, const char *rel)
{
    int wrote = snprintf(dst, n, "%s/%s", root, rel);
    if (wrote < 0 || (size_t)wrote >= n)
        die("path does not fit");
}

/* ---- device ---------------------------------------------------------- */

static VkInstance g_instance;
static VkPhysicalDevice g_phys;
static VkDevice g_dev;
static VkQueue g_queue;
static uint32_t g_family;
static VkPhysicalDeviceMemoryProperties g_memprops;
static char g_name[VK_MAX_PHYSICAL_DEVICE_NAME_SIZE];

static VkCommandPool g_pool;
static VkCommandBuffer g_cmd;
static VkFence g_fence;

static VkBuffer g_staging;
static VkDeviceMemory g_staging_mem;
static uint8_t *g_staging_map;

static int rank_of(VkPhysicalDeviceType type)
{
    switch (type) {
    case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU:
        return 0;
    case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU:
        return 1;
    case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU:
        return 2;
    case VK_PHYSICAL_DEVICE_TYPE_CPU:
        return 3;
    default:
        return 4;
    }
}

static int supports_bc(VkPhysicalDevice phys)
{
    VkPhysicalDeviceFeatures feat;
    vkGetPhysicalDeviceFeatures(phys, &feat);
    if (feat.textureCompressionBC != VK_TRUE)
        return 0;
    VkFormatProperties fp;
    vkGetPhysicalDeviceFormatProperties(phys, VK_FORMAT_BC7_UNORM_BLOCK, &fp);
    VkFormatFeatureFlags need = VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
    return (fp.optimalTilingFeatures & need) == need;
}

static void pick_device(void)
{
    uint32_t count = 0;
    chk(vkEnumeratePhysicalDevices(g_instance, &count, NULL), "enumerate devices");
    if (count == 0)
        die("no Vulkan device");
    VkPhysicalDevice *devs = calloc(count, sizeof *devs);
    if (devs == NULL)
        die("out of memory");
    chk(vkEnumeratePhysicalDevices(g_instance, &count, devs), "enumerate devices");
    const char *want = getenv("PANDA_DEVICE");
    int best = 99;
    VkPhysicalDevice chosen = VK_NULL_HANDLE;
    for (uint32_t i = 0; i < count; i++) {
        if (!supports_bc(devs[i]))
            continue;
        VkPhysicalDeviceProperties props;
        vkGetPhysicalDeviceProperties(devs[i], &props);
        if (want != NULL && want[0] != '\0' && strstr(props.deviceName, want) == NULL)
            continue;
        int rank = rank_of(props.deviceType);
        if (chosen == VK_NULL_HANDLE || rank < best) {
            chosen = devs[i];
            best = rank;
            snprintf(g_name, sizeof g_name, "%s", props.deviceName);
        }
    }
    free(devs);
    if (chosen == VK_NULL_HANDLE)
        die("no device with BC7");
    g_phys = chosen;
}

static void create_device(void)
{
    VkApplicationInfo app;
    memset(&app, 0, sizeof app);
    app.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO;
    app.pApplicationName = "panda";
    app.apiVersion = VK_API_VERSION_1_0;

    VkInstanceCreateInfo ici;
    memset(&ici, 0, sizeof ici);
    ici.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
    ici.pApplicationInfo = &app;
    chk(vkCreateInstance(&ici, NULL, &g_instance), "vkCreateInstance");

    pick_device();

    uint32_t qcount = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(g_phys, &qcount, NULL);
    VkQueueFamilyProperties *qf = calloc(qcount, sizeof *qf);
    if (qf == NULL)
        die("out of memory");
    vkGetPhysicalDeviceQueueFamilyProperties(g_phys, &qcount, qf);
    g_family = UINT32_MAX;
    for (uint32_t i = 0; i < qcount; i++) {
        if ((qf[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) != 0) {
            g_family = i;
            break;
        }
    }
    free(qf);
    if (g_family == UINT32_MAX)
        die("no graphics queue");

    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci;
    memset(&qci, 0, sizeof qci);
    qci.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;
    qci.queueFamilyIndex = g_family;
    qci.queueCount = 1;
    qci.pQueuePriorities = &prio;

    VkPhysicalDeviceFeatures feat;
    memset(&feat, 0, sizeof feat);
    feat.textureCompressionBC = VK_TRUE;

    VkDeviceCreateInfo dci;
    memset(&dci, 0, sizeof dci);
    dci.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;
    dci.queueCreateInfoCount = 1;
    dci.pQueueCreateInfos = &qci;
    dci.pEnabledFeatures = &feat;
    chk(vkCreateDevice(g_phys, &dci, NULL, &g_dev), "vkCreateDevice");
    vkGetDeviceQueue(g_dev, g_family, 0, &g_queue);
    vkGetPhysicalDeviceMemoryProperties(g_phys, &g_memprops);

    VkCommandPoolCreateInfo pci;
    memset(&pci, 0, sizeof pci);
    pci.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
    pci.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    pci.queueFamilyIndex = g_family;
    chk(vkCreateCommandPool(g_dev, &pci, NULL, &g_pool), "command pool");

    VkCommandBufferAllocateInfo ai;
    memset(&ai, 0, sizeof ai);
    ai.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
    ai.commandPool = g_pool;
    ai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    ai.commandBufferCount = 1;
    chk(vkAllocateCommandBuffers(g_dev, &ai, &g_cmd), "command buffer");

    VkFenceCreateInfo fi;
    memset(&fi, 0, sizeof fi);
    fi.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
    chk(vkCreateFence(g_dev, &fi, NULL, &g_fence), "fence");
}

static uint32_t mem_index(uint32_t bits, VkMemoryPropertyFlags want)
{
    for (uint32_t i = 0; i < g_memprops.memoryTypeCount; i++) {
        if ((bits & (1u << i)) != 0 && (g_memprops.memoryTypes[i].propertyFlags & want) == want)
            return i;
    }
    return UINT32_MAX;
}

static VkDeviceMemory alloc_for(VkMemoryRequirements req, VkMemoryPropertyFlags want, int allow_host)
{
    uint32_t idx = mem_index(req.memoryTypeBits, want);
    if (idx == UINT32_MAX && allow_host) {
        idx = mem_index(req.memoryTypeBits,
            VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    }
    if (idx == UINT32_MAX)
        die("no memory type");
    VkMemoryAllocateInfo ai;
    memset(&ai, 0, sizeof ai);
    ai.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
    ai.allocationSize = req.size;
    ai.memoryTypeIndex = idx;
    VkDeviceMemory mem = VK_NULL_HANDLE;
    chk(vkAllocateMemory(g_dev, &ai, NULL, &mem), "vkAllocateMemory");
    return mem;
}

static void begin_cmd(void)
{
    VkCommandBufferBeginInfo bi;
    memset(&bi, 0, sizeof bi);
    bi.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
    bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    chk(vkBeginCommandBuffer(g_cmd, &bi), "begin");
}

static void end_submit_wait(void)
{
    chk(vkEndCommandBuffer(g_cmd), "end");
    VkSubmitInfo si;
    memset(&si, 0, sizeof si);
    si.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
    si.commandBufferCount = 1;
    si.pCommandBuffers = &g_cmd;
    chk(vkQueueSubmit(g_queue, 1, &si, g_fence), "submit");
    chk(vkWaitForFences(g_dev, 1, &g_fence, VK_TRUE, UINT64_MAX), "wait");
    chk(vkResetFences(g_dev, 1, &g_fence), "reset fence");
    chk(vkResetCommandBuffer(g_cmd, 0), "reset cmd");
}

static void make_staging(void)
{
    VkBufferCreateInfo bi;
    memset(&bi, 0, sizeof bi);
    bi.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
    bi.size = STAGING_BYTES;
    bi.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT;
    bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    chk(vkCreateBuffer(g_dev, &bi, NULL, &g_staging), "staging buffer");
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(g_dev, g_staging, &req);
    g_staging_mem = alloc_for(req,
        VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0);
    chk(vkBindBufferMemory(g_dev, g_staging, g_staging_mem, 0), "bind staging");
    void *mapped = NULL;
    chk(vkMapMemory(g_dev, g_staging_mem, 0, STAGING_BYTES, 0, &mapped), "map staging");
    g_staging_map = mapped;
}

static VkBuffer device_buffer(VkDeviceSize size, VkBufferUsageFlags usage, VkDeviceMemory *mem)
{
    VkBufferCreateInfo bi;
    memset(&bi, 0, sizeof bi);
    bi.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
    bi.size = size;
    bi.usage = usage | VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    VkBuffer buf = VK_NULL_HANDLE;
    chk(vkCreateBuffer(g_dev, &bi, NULL, &buf), "buffer");
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(g_dev, buf, &req);
    *mem = alloc_for(req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, 1);
    chk(vkBindBufferMemory(g_dev, buf, *mem, 0), "bind buffer");
    return buf;
}

static void upload_buffer(VkBuffer dst, const void *src, VkDeviceSize n, VkAccessFlags dst_access, VkPipelineStageFlags dst_stage)
{
    if (n > STAGING_BYTES)
        die("upload larger than the staging buffer");
    memcpy(g_staging_map, src, (size_t)n);
    begin_cmd();
    VkBufferCopy copy;
    memset(&copy, 0, sizeof copy);
    copy.size = n;
    vkCmdCopyBuffer(g_cmd, g_staging, dst, 1, &copy);
    VkBufferMemoryBarrier bar;
    memset(&bar, 0, sizeof bar);
    bar.sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
    bar.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    bar.dstAccessMask = dst_access;
    bar.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    bar.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    bar.buffer = dst;
    bar.size = n;
    vkCmdPipelineBarrier(g_cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, dst_stage, 0, 0, NULL, 1, &bar, 0, NULL);
    end_submit_wait();
}

static VkBuffer host_uniform(VkDeviceSize size, VkDeviceMemory *mem, void **mapped)
{
    VkBufferCreateInfo bi;
    memset(&bi, 0, sizeof bi);
    bi.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
    bi.size = size;
    bi.usage = VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT;
    bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    VkBuffer buf = VK_NULL_HANDLE;
    chk(vkCreateBuffer(g_dev, &bi, NULL, &buf), "uniform buffer");
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(g_dev, buf, &req);
    *mem = alloc_for(req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0);
    chk(vkBindBufferMemory(g_dev, buf, *mem, 0), "bind uniform");
    chk(vkMapMemory(g_dev, *mem, 0, size, 0, mapped), "map uniform");
    return buf;
}

/* ---- textures -------------------------------------------------------- */

struct FaceCopy {
    uint32_t file_off;
    uint32_t size;
    uint32_t mip;
    uint32_t layer;
    uint32_t w;
    uint32_t h;
};

struct GpuImage {
    VkImage image;
    VkDeviceMemory mem;
    VkImageView view;
    uint32_t mips;
    uint32_t layers;
};

static VkSampler g_samp_clamp;
static VkSampler g_samp_spec;
static VkSampler g_samp_helmet;
static struct GpuImage g_brdf;
static struct GpuImage g_spec;
static struct GpuImage g_irr;
static struct GpuImage g_helmet;

static VkSampler make_sampler(VkSamplerAddressMode addr, float max_lod)
{
    VkSamplerCreateInfo si;
    memset(&si, 0, sizeof si);
    si.sType = VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO;
    si.magFilter = VK_FILTER_LINEAR;
    si.minFilter = VK_FILTER_LINEAR;
    si.mipmapMode = VK_SAMPLER_MIPMAP_MODE_LINEAR;
    si.addressModeU = addr;
    si.addressModeV = addr;
    si.addressModeW = addr;
    si.maxAnisotropy = 1.0f;
    si.minLod = 0.0f;
    si.maxLod = max_lod;
    si.borderColor = VK_BORDER_COLOR_FLOAT_TRANSPARENT_BLACK;
    VkSampler samp = VK_NULL_HANDLE;
    chk(vkCreateSampler(g_dev, &si, NULL, &samp), "sampler");
    return samp;
}

static void transition(VkImage image, uint32_t mips, uint32_t layers, VkImageLayout from, VkImageLayout to, VkAccessFlags src_a, VkAccessFlags dst_a, VkPipelineStageFlags src_s, VkPipelineStageFlags dst_s)
{
    begin_cmd();
    VkImageMemoryBarrier bar;
    memset(&bar, 0, sizeof bar);
    bar.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
    bar.srcAccessMask = src_a;
    bar.dstAccessMask = dst_a;
    bar.oldLayout = from;
    bar.newLayout = to;
    bar.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    bar.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    bar.image = image;
    bar.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
    bar.subresourceRange.levelCount = mips;
    bar.subresourceRange.layerCount = layers;
    vkCmdPipelineBarrier(g_cmd, src_s, dst_s, 0, 0, NULL, 0, NULL, 1, &bar);
    end_submit_wait();
}

static struct GpuImage upload_image(VkFormat format, uint32_t w, uint32_t h, uint32_t mips, uint32_t layers, int cube, const uint8_t *file, const struct FaceCopy *faces, uint32_t nfaces)
{
    struct GpuImage img;
    memset(&img, 0, sizeof img);
    img.mips = mips;
    img.layers = layers;

    VkImageCreateInfo ici;
    memset(&ici, 0, sizeof ici);
    ici.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
    ici.imageType = VK_IMAGE_TYPE_2D;
    ici.format = format;
    ici.extent.width = w;
    ici.extent.height = h;
    ici.extent.depth = 1;
    ici.mipLevels = mips;
    ici.arrayLayers = layers;
    ici.samples = VK_SAMPLE_COUNT_1_BIT;
    ici.tiling = VK_IMAGE_TILING_OPTIMAL;
    ici.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    ici.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    ici.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    if (cube)
        ici.flags = VK_IMAGE_CREATE_CUBE_COMPATIBLE_BIT;
    chk(vkCreateImage(g_dev, &ici, NULL, &img.image), "image");
    VkMemoryRequirements req;
    vkGetImageMemoryRequirements(g_dev, img.image, &req);
    img.mem = alloc_for(req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, 1);
    chk(vkBindImageMemory(g_dev, img.image, img.mem, 0), "bind image");

    transition(img.image, mips, layers, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 0, VK_ACCESS_TRANSFER_WRITE_BIT, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT);

    for (uint32_t i = 0; i < nfaces; i++) {
        const struct FaceCopy *face = &faces[i];
        if (face->size > STAGING_BYTES)
            die("mip larger than the staging buffer");
        memcpy(g_staging_map, file + face->file_off, face->size);
        begin_cmd();
        VkBufferImageCopy region;
        memset(&region, 0, sizeof region);
        region.imageSubresource.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
        region.imageSubresource.mipLevel = face->mip;
        region.imageSubresource.baseArrayLayer = face->layer;
        region.imageSubresource.layerCount = 1;
        region.imageExtent.width = face->w;
        region.imageExtent.height = face->h;
        region.imageExtent.depth = 1;
        vkCmdCopyBufferToImage(g_cmd, g_staging, img.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &region);
        end_submit_wait();
    }

    transition(img.image, mips, layers, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL, VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT);

    VkImageViewCreateInfo vi;
    memset(&vi, 0, sizeof vi);
    vi.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;
    vi.image = img.image;
    vi.format = format;
    if (cube)
        vi.viewType = VK_IMAGE_VIEW_TYPE_CUBE;
    else if (layers > 1)
        vi.viewType = VK_IMAGE_VIEW_TYPE_2D_ARRAY;
    else
        vi.viewType = VK_IMAGE_VIEW_TYPE_2D;
    vi.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
    vi.subresourceRange.levelCount = mips;
    vi.subresourceRange.layerCount = layers;
    chk(vkCreateImageView(g_dev, &vi, NULL, &img.view), "image view");
    return img;
}

static uint32_t mip_edge(uint32_t base, uint32_t mip)
{
    uint32_t v = base >> mip;
    return v == 0 ? 1u : v;
}

/* KTX, the same walk as the original loader: one imageSize per mip, then
 * that many bytes for every array layer and face. No padding skip. */
static struct GpuImage load_ktx(const char *path, int want_cube)
{
    size_t n = 0;
    uint8_t *file = read_all(path, &n);
    if (n < 64 || file[0] != 0xAB || file[1] != 'K' || file[2] != 'T' || file[3] != 'X')
        die("not a KTX file");
    if (rd_u32(file + 12) != 0x04030201u)
        die("KTX endianness");
    if (rd_u32(file + 28) != 0x8E8Cu)
        die("KTX is not BC7");
    uint32_t w = rd_u32(file + 36);
    uint32_t h = rd_u32(file + 40);
    uint32_t arrays = rd_u32(file + 48);
    uint32_t faces_n = rd_u32(file + 52);
    uint32_t mips = rd_u32(file + 56);
    uint32_t kv = rd_u32(file + 60);
    if (w == 0 || h == 0 || mips == 0 || faces_n == 0)
        die("KTX header");
    uint32_t layers = arrays == 0 ? 1u : arrays;
    int cube = faces_n == 6;
    if (want_cube != cube)
        die("KTX is not the expected shape");
    uint32_t image_layers = layers * faces_n;
    size_t at = 64u + kv;
    struct FaceCopy copies[256];
    uint32_t ncopies = 0;
    for (uint32_t mip = 0; mip < mips; mip++) {
        if (at + 4 > n)
            die("KTX truncated");
        uint32_t image_size = rd_u32(file + at);
        at += 4;
        for (uint32_t layer = 0; layer < layers; layer++) {
            for (uint32_t face = 0; face < faces_n; face++) {
                if (at + image_size > n)
                    die("KTX truncated");
                if (ncopies >= 256)
                    die("too many KTX faces");
                struct FaceCopy *c = &copies[ncopies++];
                c->file_off = (uint32_t)at;
                c->size = image_size;
                c->mip = mip;
                c->layer = layer * faces_n + face;
                c->w = mip_edge(w, mip);
                c->h = mip_edge(h, mip);
                at += image_size;
            }
        }
    }
    struct GpuImage img = upload_image(VK_FORMAT_BC7_UNORM_BLOCK, w, h, mips, image_layers, cube, file, copies, ncopies);
    free(file);
    return img;
}

static struct GpuImage load_brdf(const char *path)
{
    size_t n = 0;
    uint8_t *file = read_all(path, &n);
    if (n != 128u * 128u * 4u)
        die("brdf.bin is not 128x128 R16G16");
    struct FaceCopy face;
    memset(&face, 0, sizeof face);
    face.size = (uint32_t)n;
    face.w = 128;
    face.h = 128;
    struct GpuImage img = upload_image(VK_FORMAT_R16G16_UNORM, 128, 128, 1, 1, 0, file, &face, 1);
    free(file);
    return img;
}

/* ---- mesh ------------------------------------------------------------ */

static VkBuffer g_idx;
static VkBuffer g_pos;
static VkBuffer g_nrm;
static VkBuffer g_uv;
static VkDeviceMemory g_idx_mem;
static VkDeviceMemory g_pos_mem;
static VkDeviceMemory g_nrm_mem;
static VkDeviceMemory g_uv_mem;
static uint32_t g_index_count;

static long key_num(const char **pp, const char *end, const char *key)
{
    const char *p = *pp;
    size_t kn = strlen(key);
    while (p + kn < end) {
        if (memcmp(p, key, kn) == 0) {
            p += kn;
            while (p < end && (*p < '0' || *p > '9') && *p != '-')
                p++;
            if (p >= end)
                return -1;
            char *e = NULL;
            long v = strtol(p, &e, 10);
            if (e == p)
                return -1;
            *pp = e;
            return v;
        }
        p++;
    }
    return -1;
}

static void load_mesh(const char *root)
{
    char path[1024];
    join_path(path, sizeof path, root, "models/DamagedHelmet.gltf");
    size_t gn = 0;
    uint8_t *gltf = read_all(path, &gn);
    const char *text = (const char *)gltf;
    const char *bv = strstr(text, "\"bufferViews\"");
    const char *bu = bv == NULL ? NULL : strstr(bv, "\"buffers\"");
    if (bv == NULL || bu == NULL)
        die("glTF has no bufferViews");
    const char *p = bv;
    long len[4];
    long off[4];
    for (int i = 0; i < 4; i++) {
        len[i] = key_num(&p, bu, "\"byteLength\"");
        off[i] = key_num(&p, bu, "\"byteOffset\"");
        if (len[i] < 0 || off[i] < 0)
            die("glTF bufferView");
    }
    free(gltf);
    if (len[0] % 2 != 0)
        die("index buffer is not u16");
    join_path(path, sizeof path, root, "models/DamagedHelmet.bin");
    size_t bn = 0;
    uint8_t *bin = read_all(path, &bn);
    for (int i = 0; i < 4; i++) {
        if ((size_t)off[i] + (size_t)len[i] > bn)
            die("bufferView past the bin");
    }
    g_index_count = (uint32_t)(len[0] / 2);
    VkAccessFlags vread = VK_ACCESS_VERTEX_ATTRIBUTE_READ_BIT;
    VkPipelineStageFlags vin = VK_PIPELINE_STAGE_VERTEX_INPUT_BIT;
    g_idx = device_buffer((VkDeviceSize)len[0], VK_BUFFER_USAGE_INDEX_BUFFER_BIT, &g_idx_mem);
    upload_buffer(g_idx, bin + off[0], (VkDeviceSize)len[0], VK_ACCESS_INDEX_READ_BIT, vin);
    g_pos = device_buffer((VkDeviceSize)len[1], VK_BUFFER_USAGE_VERTEX_BUFFER_BIT, &g_pos_mem);
    upload_buffer(g_pos, bin + off[1], (VkDeviceSize)len[1], vread, vin);
    g_nrm = device_buffer((VkDeviceSize)len[2], VK_BUFFER_USAGE_VERTEX_BUFFER_BIT, &g_nrm_mem);
    upload_buffer(g_nrm, bin + off[2], (VkDeviceSize)len[2], vread, vin);
    g_uv = device_buffer((VkDeviceSize)len[3], VK_BUFFER_USAGE_VERTEX_BUFFER_BIT, &g_uv_mem);
    upload_buffer(g_uv, bin + off[3], (VkDeviceSize)len[3], vread, vin);
    free(bin);
}

/* ---- pipeline -------------------------------------------------------- */

static VkRenderPass g_pass;
static VkPipelineLayout g_layout;
static VkPipeline g_pipe;
static VkDescriptorSet g_sets[2];
static VkBuffer g_ubo_view;
static VkBuffer g_ubo_render;
static VkDeviceMemory g_ubo_view_mem;
static VkDeviceMemory g_ubo_render_mem;
static void *g_ubo_view_map;
static void *g_ubo_render_map;

static VkShaderModule load_spv(const char *path)
{
    size_t n = 0;
    uint8_t *bytes = read_all(path, &n);
    if (n < 4 || bytes[0] != 0x03 || bytes[1] != 0x02 || bytes[2] != 0x23 || bytes[3] != 0x07)
        die("shader is not SPIR-V");
    if ((n % 4) != 0)
        die("SPIR-V length");
    VkShaderModuleCreateInfo si;
    memset(&si, 0, sizeof si);
    si.sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO;
    si.codeSize = n;
    si.pCode = (const uint32_t *)bytes;
    VkShaderModule mod = VK_NULL_HANDLE;
    chk(vkCreateShaderModule(g_dev, &si, NULL, &mod), "shader module");
    free(bytes);
    return mod;
}

static VkDescriptorSetLayout set_layout(const VkDescriptorSetLayoutBinding *binds, uint32_t n)
{
    VkDescriptorSetLayoutCreateInfo ci;
    memset(&ci, 0, sizeof ci);
    ci.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO;
    ci.bindingCount = n;
    ci.pBindings = binds;
    VkDescriptorSetLayout layout = VK_NULL_HANDLE;
    chk(vkCreateDescriptorSetLayout(g_dev, &ci, NULL, &layout), "set layout");
    return layout;
}

static void write_ubo(VkDescriptorSet set, uint32_t binding, VkBuffer buf, VkDeviceSize range)
{
    VkDescriptorBufferInfo info;
    memset(&info, 0, sizeof info);
    info.buffer = buf;
    info.range = range;
    VkWriteDescriptorSet w;
    memset(&w, 0, sizeof w);
    w.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
    w.dstSet = set;
    w.dstBinding = binding;
    w.descriptorCount = 1;
    w.descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
    w.pBufferInfo = &info;
    vkUpdateDescriptorSets(g_dev, 1, &w, 0, NULL);
}

static void write_sampler(VkDescriptorSet set, uint32_t binding, VkImageView view, VkSampler samp)
{
    VkDescriptorImageInfo info;
    memset(&info, 0, sizeof info);
    info.sampler = samp;
    info.imageView = view;
    info.imageLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    VkWriteDescriptorSet w;
    memset(&w, 0, sizeof w);
    w.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
    w.dstSet = set;
    w.dstBinding = binding;
    w.descriptorCount = 1;
    w.descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    w.pImageInfo = &info;
    vkUpdateDescriptorSets(g_dev, 1, &w, 0, NULL);
}

static void create_pipeline(const char *root)
{
    char path[1024];
    g_ubo_view = host_uniform(256, &g_ubo_view_mem, &g_ubo_view_map);
    g_ubo_render = host_uniform(256, &g_ubo_render_mem, &g_ubo_render_map);

    VkDescriptorSetLayoutBinding global[4];
    memset(global, 0, sizeof global);
    global[0].binding = 0;
    global[0].descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
    global[0].descriptorCount = 1;
    global[0].stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT;
    global[1].binding = 1;
    global[1].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    global[1].descriptorCount = 1;
    global[1].stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT;
    global[2].binding = 2;
    global[2].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    global[2].descriptorCount = 1;
    global[2].stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT;
    global[3].binding = 3;
    global[3].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    global[3].descriptorCount = 1;
    global[3].stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT;

    VkDescriptorSetLayoutBinding local[2];
    memset(local, 0, sizeof local);
    local[0].binding = 0;
    local[0].descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
    local[0].descriptorCount = 1;
    local[0].stageFlags = VK_SHADER_STAGE_VERTEX_BIT;
    local[1].binding = 1;
    local[1].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    local[1].descriptorCount = 1;
    local[1].stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT;

    VkDescriptorSetLayout layouts[2];
    layouts[0] = set_layout(global, 4);
    layouts[1] = set_layout(local, 2);

    VkDescriptorPoolSize sizes[2];
    memset(sizes, 0, sizeof sizes);
    sizes[0].type = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
    sizes[0].descriptorCount = 2;
    sizes[1].type = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    sizes[1].descriptorCount = 4;
    VkDescriptorPoolCreateInfo pooli;
    memset(&pooli, 0, sizeof pooli);
    pooli.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;
    pooli.maxSets = 2;
    pooli.poolSizeCount = 2;
    pooli.pPoolSizes = sizes;
    VkDescriptorPool pool = VK_NULL_HANDLE;
    chk(vkCreateDescriptorPool(g_dev, &pooli, NULL, &pool), "descriptor pool");

    VkDescriptorSetAllocateInfo alloc;
    memset(&alloc, 0, sizeof alloc);
    alloc.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;
    alloc.descriptorPool = pool;
    alloc.descriptorSetCount = 2;
    alloc.pSetLayouts = layouts;
    chk(vkAllocateDescriptorSets(g_dev, &alloc, g_sets), "descriptor sets");

    write_ubo(g_sets[0], 0, g_ubo_render, RENDER_BYTES);
    write_sampler(g_sets[0], 1, g_brdf.view, g_samp_clamp);
    write_sampler(g_sets[0], 2, g_spec.view, g_samp_spec);
    write_sampler(g_sets[0], 3, g_irr.view, g_samp_clamp);
    write_ubo(g_sets[1], 0, g_ubo_view, VIEW_BYTES);
    write_sampler(g_sets[1], 1, g_helmet.view, g_samp_helmet);

    VkPipelineLayoutCreateInfo pli;
    memset(&pli, 0, sizeof pli);
    pli.sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO;
    pli.setLayoutCount = 2;
    pli.pSetLayouts = layouts;
    chk(vkCreatePipelineLayout(g_dev, &pli, NULL, &g_layout), "pipeline layout");

    VkAttachmentDescription atts[2];
    memset(atts, 0, sizeof atts);
    atts[0].format = VK_FORMAT_R8G8B8A8_UNORM;
    atts[0].samples = VK_SAMPLE_COUNT_1_BIT;
    atts[0].loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
    atts[0].storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    atts[0].stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
    atts[0].stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
    atts[0].initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    atts[0].finalLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    atts[1].format = VK_FORMAT_D32_SFLOAT;
    atts[1].samples = VK_SAMPLE_COUNT_1_BIT;
    atts[1].loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
    atts[1].storeOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
    atts[1].stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
    atts[1].stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
    atts[1].initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    atts[1].finalLayout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL;

    VkAttachmentReference color_ref;
    memset(&color_ref, 0, sizeof color_ref);
    color_ref.attachment = 0;
    color_ref.layout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
    VkAttachmentReference depth_ref;
    memset(&depth_ref, 0, sizeof depth_ref);
    depth_ref.attachment = 1;
    depth_ref.layout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL;

    VkSubpassDescription sub;
    memset(&sub, 0, sizeof sub);
    sub.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS;
    sub.colorAttachmentCount = 1;
    sub.pColorAttachments = &color_ref;
    sub.pDepthStencilAttachment = &depth_ref;

    VkSubpassDependency deps[2];
    memset(deps, 0, sizeof deps);
    deps[0].srcSubpass = VK_SUBPASS_EXTERNAL;
    deps[0].dstSubpass = 0;
    deps[0].srcStageMask = VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT;
    deps[0].dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT | VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT;
    deps[0].dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT;
    deps[1].srcSubpass = 0;
    deps[1].dstSubpass = VK_SUBPASS_EXTERNAL;
    deps[1].srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT;
    deps[1].dstStageMask = VK_PIPELINE_STAGE_TRANSFER_BIT;
    deps[1].srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
    deps[1].dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;

    VkRenderPassCreateInfo rpi;
    memset(&rpi, 0, sizeof rpi);
    rpi.sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO;
    rpi.attachmentCount = 2;
    rpi.pAttachments = atts;
    rpi.subpassCount = 1;
    rpi.pSubpasses = &sub;
    rpi.dependencyCount = 2;
    rpi.pDependencies = deps;
    chk(vkCreateRenderPass(g_dev, &rpi, NULL, &g_pass), "render pass");

    join_path(path, sizeof path, root, "shaders/pbr2.vert.spv");
    VkShaderModule vert = load_spv(path);
    join_path(path, sizeof path, root, "shaders/pbr2.frag.spv");
    VkShaderModule frag = load_spv(path);

    VkPipelineShaderStageCreateInfo stages[2];
    memset(stages, 0, sizeof stages);
    stages[0].sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    stages[0].stage = VK_SHADER_STAGE_VERTEX_BIT;
    stages[0].module = vert;
    stages[0].pName = "main";
    stages[1].sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    stages[1].stage = VK_SHADER_STAGE_FRAGMENT_BIT;
    stages[1].module = frag;
    stages[1].pName = "main";

    VkVertexInputBindingDescription binds[3];
    memset(binds, 0, sizeof binds);
    binds[0].binding = 0;
    binds[0].stride = 12;
    binds[0].inputRate = VK_VERTEX_INPUT_RATE_VERTEX;
    binds[1].binding = 1;
    binds[1].stride = 12;
    binds[1].inputRate = VK_VERTEX_INPUT_RATE_VERTEX;
    binds[2].binding = 2;
    binds[2].stride = 8;
    binds[2].inputRate = VK_VERTEX_INPUT_RATE_VERTEX;

    VkVertexInputAttributeDescription attrs[3];
    memset(attrs, 0, sizeof attrs);
    attrs[0].location = 0;
    attrs[0].binding = 0;
    attrs[0].format = VK_FORMAT_R32G32B32_SFLOAT;
    attrs[1].location = 1;
    attrs[1].binding = 1;
    attrs[1].format = VK_FORMAT_R32G32B32_SFLOAT;
    attrs[2].location = 2;
    attrs[2].binding = 2;
    attrs[2].format = VK_FORMAT_R32G32_SFLOAT;

    VkPipelineVertexInputStateCreateInfo vi;
    memset(&vi, 0, sizeof vi);
    vi.sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO;
    vi.vertexBindingDescriptionCount = 3;
    vi.pVertexBindingDescriptions = binds;
    vi.vertexAttributeDescriptionCount = 3;
    vi.pVertexAttributeDescriptions = attrs;

    VkPipelineInputAssemblyStateCreateInfo ia;
    memset(&ia, 0, sizeof ia);
    ia.sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO;
    ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;

    VkPipelineViewportStateCreateInfo vp;
    memset(&vp, 0, sizeof vp);
    vp.sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO;
    vp.viewportCount = 1;
    vp.scissorCount = 1;

    VkPipelineRasterizationStateCreateInfo rs;
    memset(&rs, 0, sizeof rs);
    rs.sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO;
    rs.polygonMode = VK_POLYGON_MODE_FILL;
    rs.cullMode = VK_CULL_MODE_NONE;
    rs.frontFace = VK_FRONT_FACE_CLOCKWISE;
    rs.lineWidth = 1.0f;

    VkPipelineMultisampleStateCreateInfo ms;
    memset(&ms, 0, sizeof ms);
    ms.sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO;
    ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;

    VkPipelineDepthStencilStateCreateInfo ds;
    memset(&ds, 0, sizeof ds);
    ds.sType = VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO;
    ds.depthTestEnable = VK_TRUE;
    ds.depthWriteEnable = VK_TRUE;
    ds.depthCompareOp = VK_COMPARE_OP_LESS_OR_EQUAL;

    VkPipelineColorBlendAttachmentState blend_att;
    memset(&blend_att, 0, sizeof blend_att);
    blend_att.colorWriteMask = 0xF;
    VkPipelineColorBlendStateCreateInfo blend;
    memset(&blend, 0, sizeof blend);
    blend.sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO;
    blend.attachmentCount = 1;
    blend.pAttachments = &blend_att;

    VkDynamicState dyn_states[2] = { VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR };
    VkPipelineDynamicStateCreateInfo dyn;
    memset(&dyn, 0, sizeof dyn);
    dyn.sType = VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO;
    dyn.dynamicStateCount = 2;
    dyn.pDynamicStates = dyn_states;

    VkGraphicsPipelineCreateInfo pi;
    memset(&pi, 0, sizeof pi);
    pi.sType = VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO;
    pi.stageCount = 2;
    pi.pStages = stages;
    pi.pVertexInputState = &vi;
    pi.pInputAssemblyState = &ia;
    pi.pViewportState = &vp;
    pi.pRasterizationState = &rs;
    pi.pMultisampleState = &ms;
    pi.pDepthStencilState = &ds;
    pi.pColorBlendState = &blend;
    pi.pDynamicState = &dyn;
    pi.layout = g_layout;
    pi.renderPass = g_pass;
    chk(vkCreateGraphicsPipelines(g_dev, VK_NULL_HANDLE, 1, &pi, NULL, &g_pipe), "pipeline");
    vkDestroyShaderModule(g_dev, vert, NULL);
    vkDestroyShaderModule(g_dev, frag, NULL);
}

/* ---- target ---------------------------------------------------------- */

static uint32_t g_tw;
static uint32_t g_th;
static VkImage g_color;
static VkDeviceMemory g_color_mem;
static VkImageView g_color_view;
static VkImage g_depth;
static VkDeviceMemory g_depth_mem;
static VkImageView g_depth_view;
static VkFramebuffer g_fb;
static VkBuffer g_readback;
static VkDeviceMemory g_readback_mem;
static void *g_readback_map;
static VkDeviceSize g_readback_cap;

static void destroy_target(void)
{
    if (g_fb != VK_NULL_HANDLE)
        vkDestroyFramebuffer(g_dev, g_fb, NULL);
    if (g_color_view != VK_NULL_HANDLE)
        vkDestroyImageView(g_dev, g_color_view, NULL);
    if (g_depth_view != VK_NULL_HANDLE)
        vkDestroyImageView(g_dev, g_depth_view, NULL);
    if (g_color != VK_NULL_HANDLE)
        vkDestroyImage(g_dev, g_color, NULL);
    if (g_depth != VK_NULL_HANDLE)
        vkDestroyImage(g_dev, g_depth, NULL);
    if (g_color_mem != VK_NULL_HANDLE)
        vkFreeMemory(g_dev, g_color_mem, NULL);
    if (g_depth_mem != VK_NULL_HANDLE)
        vkFreeMemory(g_dev, g_depth_mem, NULL);
    g_fb = VK_NULL_HANDLE;
    g_color_view = VK_NULL_HANDLE;
    g_depth_view = VK_NULL_HANDLE;
    g_color = VK_NULL_HANDLE;
    g_depth = VK_NULL_HANDLE;
    g_color_mem = VK_NULL_HANDLE;
    g_depth_mem = VK_NULL_HANDLE;
    g_tw = 0;
    g_th = 0;
}

static VkImage make_target_image(VkFormat format, uint32_t w, uint32_t h, VkImageUsageFlags usage, VkDeviceMemory *mem)
{
    VkImageCreateInfo ici;
    memset(&ici, 0, sizeof ici);
    ici.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
    ici.imageType = VK_IMAGE_TYPE_2D;
    ici.format = format;
    ici.extent.width = w;
    ici.extent.height = h;
    ici.extent.depth = 1;
    ici.mipLevels = 1;
    ici.arrayLayers = 1;
    ici.samples = VK_SAMPLE_COUNT_1_BIT;
    ici.tiling = VK_IMAGE_TILING_OPTIMAL;
    ici.usage = usage;
    ici.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    ici.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    VkImage image = VK_NULL_HANDLE;
    chk(vkCreateImage(g_dev, &ici, NULL, &image), "target image");
    VkMemoryRequirements req;
    vkGetImageMemoryRequirements(g_dev, image, &req);
    *mem = alloc_for(req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, 1);
    chk(vkBindImageMemory(g_dev, image, *mem, 0), "bind target");
    return image;
}

static VkImageView make_target_view(VkImage image, VkFormat format, VkImageAspectFlags aspect)
{
    VkImageViewCreateInfo vi;
    memset(&vi, 0, sizeof vi);
    vi.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;
    vi.image = image;
    vi.viewType = VK_IMAGE_VIEW_TYPE_2D;
    vi.format = format;
    vi.subresourceRange.aspectMask = aspect;
    vi.subresourceRange.levelCount = 1;
    vi.subresourceRange.layerCount = 1;
    VkImageView view = VK_NULL_HANDLE;
    chk(vkCreateImageView(g_dev, &vi, NULL, &view), "target view");
    return view;
}

static void ensure_readback(VkDeviceSize bytes)
{
    if (g_readback != VK_NULL_HANDLE && g_readback_cap >= bytes)
        return;
    if (g_readback_map != NULL)
        vkUnmapMemory(g_dev, g_readback_mem);
    if (g_readback != VK_NULL_HANDLE)
        vkDestroyBuffer(g_dev, g_readback, NULL);
    if (g_readback_mem != VK_NULL_HANDLE)
        vkFreeMemory(g_dev, g_readback_mem, NULL);
    VkBufferCreateInfo bi;
    memset(&bi, 0, sizeof bi);
    bi.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
    bi.size = bytes;
    bi.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    chk(vkCreateBuffer(g_dev, &bi, NULL, &g_readback), "readback");
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(g_dev, g_readback, &req);
    g_readback_mem = alloc_for(req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0);
    chk(vkBindBufferMemory(g_dev, g_readback, g_readback_mem, 0), "bind readback");
    chk(vkMapMemory(g_dev, g_readback_mem, 0, bytes, 0, &g_readback_map), "map readback");
    g_readback_cap = bytes;
}

static void ensure_target(uint32_t w, uint32_t h)
{
    if (g_tw == w && g_th == h)
        return;
    destroy_target();
    g_color = make_target_image(VK_FORMAT_R8G8B8A8_UNORM, w, h,
        VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT, &g_color_mem);
    g_depth = make_target_image(VK_FORMAT_D32_SFLOAT, w, h, VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT, &g_depth_mem);
    g_color_view = make_target_view(g_color, VK_FORMAT_R8G8B8A8_UNORM, VK_IMAGE_ASPECT_COLOR_BIT);
    g_depth_view = make_target_view(g_depth, VK_FORMAT_D32_SFLOAT, VK_IMAGE_ASPECT_DEPTH_BIT);
    VkImageView views[2] = { g_color_view, g_depth_view };
    VkFramebufferCreateInfo fi;
    memset(&fi, 0, sizeof fi);
    fi.sType = VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO;
    fi.renderPass = g_pass;
    fi.attachmentCount = 2;
    fi.pAttachments = views;
    fi.width = w;
    fi.height = h;
    fi.layers = 1;
    chk(vkCreateFramebuffer(g_dev, &fi, NULL, &g_fb), "framebuffer");
    ensure_readback((VkDeviceSize)w * h * 4u);
    g_tw = w;
    g_th = h;
}

/* Draw the header's uniforms into RGBA8 at `out` (w*h*4 bytes). */
static int draw_frame(const uint8_t *header, uint32_t w, uint32_t h, uint8_t *out)
{
    if (w == 0 || h == 0 || w > MAX_EDGE || h > MAX_EDGE)
        return 0;
    ensure_target(w, h);
    memcpy(g_ubo_view_map, header + OFF_MVP, VIEW_BYTES);
    memcpy(g_ubo_render_map, header + OFF_RENDER, RENDER_BYTES);

    begin_cmd();
    VkBufferMemoryBarrier ubars[2];
    memset(ubars, 0, sizeof ubars);
    ubars[0].sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
    ubars[0].srcAccessMask = VK_ACCESS_HOST_WRITE_BIT;
    ubars[0].dstAccessMask = VK_ACCESS_UNIFORM_READ_BIT;
    ubars[0].srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    ubars[0].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    ubars[0].buffer = g_ubo_view;
    ubars[0].size = VIEW_BYTES;
    ubars[1] = ubars[0];
    ubars[1].buffer = g_ubo_render;
    ubars[1].size = RENDER_BYTES;
    vkCmdPipelineBarrier(g_cmd, VK_PIPELINE_STAGE_HOST_BIT,
        VK_PIPELINE_STAGE_VERTEX_SHADER_BIT | VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT,
        0, 0, NULL, 2, ubars, 0, NULL);

    VkClearValue clears[2];
    memset(clears, 0, sizeof clears);
    clears[0].color.float32[0] = CLEAR_R;
    clears[0].color.float32[1] = CLEAR_G;
    clears[0].color.float32[2] = CLEAR_B;
    clears[0].color.float32[3] = 1.0f;
    clears[1].depthStencil.depth = 1.0f;

    VkRenderPassBeginInfo rp;
    memset(&rp, 0, sizeof rp);
    rp.sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO;
    rp.renderPass = g_pass;
    rp.framebuffer = g_fb;
    rp.renderArea.extent.width = w;
    rp.renderArea.extent.height = h;
    rp.clearValueCount = 2;
    rp.pClearValues = clears;
    vkCmdBeginRenderPass(g_cmd, &rp, VK_SUBPASS_CONTENTS_INLINE);
    vkCmdBindPipeline(g_cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, g_pipe);
    vkCmdBindDescriptorSets(g_cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, g_layout, 0, 2, g_sets, 0, NULL);
    VkBuffer vbufs[3] = { g_pos, g_nrm, g_uv };
    VkDeviceSize voffs[3] = { 0, 0, 0 };
    vkCmdBindVertexBuffers(g_cmd, 0, 3, vbufs, voffs);
    vkCmdBindIndexBuffer(g_cmd, g_idx, 0, VK_INDEX_TYPE_UINT16);
    VkViewport viewport;
    memset(&viewport, 0, sizeof viewport);
    viewport.width = (float)w;
    viewport.height = (float)h;
    viewport.maxDepth = 1.0f;
    vkCmdSetViewport(g_cmd, 0, 1, &viewport);
    VkRect2D scissor;
    memset(&scissor, 0, sizeof scissor);
    scissor.extent.width = w;
    scissor.extent.height = h;
    vkCmdSetScissor(g_cmd, 0, 1, &scissor);
    vkCmdDrawIndexed(g_cmd, g_index_count, 1, 0, 0, 0);
    vkCmdEndRenderPass(g_cmd);

    VkBufferImageCopy region;
    memset(&region, 0, sizeof region);
    region.imageSubresource.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
    region.imageSubresource.layerCount = 1;
    region.imageExtent.width = w;
    region.imageExtent.height = h;
    region.imageExtent.depth = 1;
    vkCmdCopyImageToBuffer(g_cmd, g_color, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, g_readback, 1, &region);

    VkBufferMemoryBarrier rb;
    memset(&rb, 0, sizeof rb);
    rb.sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
    rb.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    rb.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
    rb.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    rb.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    rb.buffer = g_readback;
    rb.size = (VkDeviceSize)w * h * 4u;
    vkCmdPipelineBarrier(g_cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 0, NULL, 1, &rb, 0, NULL);
    end_submit_wait();

    memcpy(out, g_readback_map, (size_t)w * h * 4u);
    return 1;
}

static void load_assets(const char *root)
{
    char path[1024];
    make_staging();
    load_mesh(root);
    join_path(path, sizeof path, root, "images/brdf.bin");
    g_brdf = load_brdf(path);
    join_path(path, sizeof path, root, "images/storm/specular_cubemap.ktx");
    g_spec = load_ktx(path, 1);
    join_path(path, sizeof path, root, "images/storm/irr_cubemap.ktx");
    g_irr = load_ktx(path, 1);
    join_path(path, sizeof path, root, "images/damaged_helmet.ktx");
    g_helmet = load_ktx(path, 0);
    g_samp_clamp = make_sampler(VK_SAMPLER_ADDRESS_MODE_REPEAT, 0.0f);
    g_samp_spec = make_sampler(VK_SAMPLER_ADDRESS_MODE_REPEAT, (float)g_spec.mips);
    g_samp_helmet = make_sampler(VK_SAMPLER_ADDRESS_MODE_REPEAT, (float)g_helmet.mips);
    create_pipeline(root);
    printf("device %s\n", g_name);
    fflush(stdout);
}

static int render_file(const char *request, const char *out_path, const char *assets)
{
    create_device();
    load_assets(assets);
    size_t n = 0;
    uint8_t *header = read_all(request, &n);
    if (n < OFF_NAME)
        die("request header is short");
    uint32_t w = rd_u32(header + OFF_WIDTH);
    uint32_t h = rd_u32(header + OFF_HEIGHT);
    size_t pixels = (size_t)w * h * 4u;
    uint8_t *rgba = malloc(pixels);
    if (rgba == NULL)
        die("out of memory");
    if (!draw_frame(header, w, h, rgba))
        die("frame size");
    FILE *f = fopen(out_path, "wb");
    if (f == NULL)
        die("open output");
    if (fwrite(rgba, 1, pixels, f) != pixels)
        die("write output");
    fclose(f);
    free(rgba);
    free(header);
    return 0;
}

static int serve(const char *shm_path, const char *assets)
{
    int fd = open(shm_path, O_RDWR);
    if (fd < 0) {
        fprintf(stderr, "vkrender: open %s: %s\n", shm_path, strerror(errno));
        return 1;
    }
    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_size < PIXEL_OFF)
        die("shared window is short");
    void *shm = mmap(NULL, (size_t)st.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (shm == MAP_FAILED)
        die("mmap");
    close(fd);
    create_device();
    load_assets(assets);
    uint8_t *base = shm;
    while (!g_stop) {
        uint32_t seq = __atomic_load_n((uint32_t *)(base + OFF_SEQ), __ATOMIC_ACQUIRE);
        uint32_t ack = __atomic_load_n((uint32_t *)(base + OFF_ACK), __ATOMIC_RELAXED);
        if (seq == 0 || seq == ack || rd_u32(base + OFF_MAGIC) != MAGIC || rd_u32(base + OFF_VERSION) != 1u) {
            usleep(2000);
            continue;
        }
        uint8_t snap[HEADER_COPY];
        memcpy(snap, base, HEADER_COPY);
        uint32_t again = __atomic_load_n((uint32_t *)(base + OFF_SEQ), __ATOMIC_ACQUIRE);
        if (again != seq)
            continue;
        uint32_t w = rd_u32(snap + OFF_WIDTH);
        uint32_t h = rd_u32(snap + OFF_HEIGHT);
        size_t need = (size_t)PIXEL_OFF + (size_t)w * h * 4u;
        if (w == 0 || h == 0 || w > MAX_EDGE || h > MAX_EDGE || need > (size_t)st.st_size) {
            usleep(2000);
            continue;
        }
        if (!draw_frame(snap, w, h, base + PIXEL_OFF))
            continue;
        memset(base + OFF_NAME, 0, NAME_BYTES);
        memcpy(base + OFF_NAME, g_name, NAME_BYTES - 1);
        uint32_t live = __atomic_load_n((uint32_t *)(base + OFF_SEQ), __ATOMIC_ACQUIRE);
        if (live == seq)
            __atomic_store_n((uint32_t *)(base + OFF_ACK), seq, __ATOMIC_SEQ_CST);
    }
    return 0;
}

int main(int argc, char **argv)
{
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_stop;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    if (argc == 5 && strcmp(argv[1], "render") == 0)
        return render_file(argv[2], argv[3], argv[4]);
    if (argc == 4 && strcmp(argv[1], "daemon") == 0)
        return serve(argv[2], argv[3]);
    fprintf(stderr, "usage: vkrender render request.bin out.rgba assets | vkrender daemon shm assets\n");
    return 2;
}
