// livewin: the live picture of single windows, small, for the glass of the islands.
//
//   livewin FILE N FPS IDENTIFIER...
//   livewin FILE N FPS output:NAME
//
// With output:NAME it captures that whole screen instead: everything niri draws there, wallpaper and bar included, except
// layers with the rule  block-out-from "screen-capture" kind="hide",  which is how the islands stay out of it.
// Captures every named window (ext-foreign-toplevel-list identifiers) through ext-image-copy-capture, shrinks each frame
// N times and puts it into FILE (created 0600, shared memory). niri only sends a frame when the window has changed, so a
// still window costs nothing. A window's own picture never holds what lies over it: no island ends up in its own glass.
// The picture stays on the graphics card: niri draws into a buffer there, this program shrinks it there and reads back only
// the small result. (Through shared memory niri itself has to fetch every full picture, and the whole desktop drops
// frames. That way remains as the fallback, or with LIVEWIN_SHM=1. LIVEWIN_CARD=1: not even the first picture goes that way.)
// Runs until stdin closes, so it can never outlive the island that started it.
//
// LIVEWIN_FIT=WxH: for pictures that are to be sharp. Each becomes as large as fits into W x H pixels, in one good step (Lanczos),
// with its transparency (rows of BGRA, premultiplied; N is not used), and without the shadow that a program draws round its
// window: IDENTIFIER is then ID:WxH with the size of the window itself. The slots are W * H * 4 + 16 bytes, rounded up to 4096.
//
// FILE: for each window a slot of SLOT bytes: uint32 seq (odd while being written), width, height, stamp; then BGR rows.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <dirent.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <gbm.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include "dmabuf.h"
#include "copy.h"
#include "source.h"
#include "toplevel.h"

#define SLOT (4 << 20)
#define MAXW 24
#define FMT (fit_w ? GBM_FORMAT_ARGB8888 : GBM_FORMAT_XRGB8888)

struct win {
    const char *want;
    struct ext_foreign_toplevel_handle_v1 *handle;
    struct ext_image_copy_capture_session_v1 *session;
    struct ext_image_copy_capture_frame_v1 *frame;
    struct wl_buffer *buffer;
    uint8_t *px;
    size_t len;
    uint32_t w, h, nw, nh, fmt;
    int ready, busy, dead, has_fmt;
    double next, cost;
    int seen;
    uint8_t *slot;
    dev_t dev;
    uint64_t mods[128];
    int nmods, tried, dma;                                     // dma: the current buffer is on the graphics card
    struct gbm_bo *bo;
    EGLImageKHR image;
    GLuint tex, fbo, small;
    uint32_t gw, gh, mx, my, cx, cy, cw, ch;                  // the window itself: asked for; margins; where it is in the picture
    int known, found;                                         // mx, my are known; cx… are found for this buffer
};
struct screen { struct wl_output *o; char name[64]; struct screen *next; };
struct handle { struct ext_foreign_toplevel_handle_v1 *h; char id[128]; struct handle *next; };

static struct wl_shm *shm;
static struct zwp_linux_dmabuf_v1 *dmabuf;
static struct ext_foreign_toplevel_list_v1 *list;
static struct ext_foreign_toplevel_image_capture_source_manager_v1 *sources;
static struct ext_image_copy_capture_manager_v1 *copy;
static struct ext_output_image_capture_source_manager_v1 *osources;
static struct screen *screens;
static struct handle *handles;
static struct win wins[MAXW];
static int count, N;
static uint32_t fit_w, fit_h;                             // LIVEWIN_FIT, else 0
static size_t slot_len = SLOT;
static double gap, next_live;

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }

// ---- screens
static void o_geo(void *d, struct wl_output *o, int32_t a, int32_t b, int32_t c, int32_t e, int32_t f, const char *g, const char *h, int32_t i) {}
static void o_mode(void *d, struct wl_output *o, uint32_t a, int32_t b, int32_t c, int32_t e) {}
static void o_done(void *d, struct wl_output *o) {}
static void o_scale(void *d, struct wl_output *o, int32_t a) {}
static void o_name(void *d, struct wl_output *o, const char *s) { snprintf(((struct screen *)d)->name, 64, "%s", s); }
static void o_desc(void *d, struct wl_output *o, const char *s) {}
static const struct wl_output_listener o_l = {o_geo, o_mode, o_done, o_scale, o_name, o_desc};

// ---- toplevels
static void h_closed(void *d, struct ext_foreign_toplevel_handle_v1 *h) {
    for (int i = 0; i < count; i++) if (wins[i].handle == h) wins[i].dead = 1;
}
static void h_done(void *d, struct ext_foreign_toplevel_handle_v1 *h) {}
static void h_text(void *d, struct ext_foreign_toplevel_handle_v1 *h, const char *s) {}
static void h_id(void *d, struct ext_foreign_toplevel_handle_v1 *h, const char *s) {
    char *to = ((struct handle *)d)->id, some[14] = {0};
    size_t len = strlen(s);
    int hex = len > 0 && strspn(s, "0123456789abcdefABCDEF") == len;
    if ((len == 32 && hex) || (hex && getenv("LIVEWIN_HEX"))) {          // Umbriel's 32-hex names & Hyprland's stableId
        memcpy(some, s, len < 13 ? len : 13);
        snprintf(to, 128, "%lld", strtoll(some, 0, 16));
    } else snprintf(to, 128, "%s", s);
}
static const struct ext_foreign_toplevel_handle_v1_listener h_l = {h_closed, h_done, h_text, h_text, h_id};
static void l_top(void *d, struct ext_foreign_toplevel_list_v1 *l, struct ext_foreign_toplevel_handle_v1 *h) {
    struct handle *n = calloc(1, sizeof *n);
    n->h = h; n->next = handles; handles = n;
    ext_foreign_toplevel_handle_v1_add_listener(h, &h_l, n);
}
static void l_fin(void *d, struct ext_foreign_toplevel_list_v1 *l) {}
static const struct ext_foreign_toplevel_list_v1_listener l_l = {l_top, l_fin};

// ---- graphics card
static struct gbm_device *gbm;
static EGLDisplay egl = EGL_NO_DISPLAY;
static PFNEGLCREATEIMAGEKHRPROC make_image;
static PFNEGLDESTROYIMAGEKHRPROC drop_image;
static PFNGLEGLIMAGETARGETTEXTURE2DOESPROC image_to_texture;
static int gpu;                                         // 0 not tried, 1 works, -1 does not

static GLuint two;                                      // LIVEWIN_FIT: shrinks along one direction
static GLint u_px, u_from, u_way, u_lim, u_k;

static GLuint shader(GLenum kind, const char *src) {
    GLuint s = glCreateShader(kind); GLint ok = 0;
    glShaderSource(s, 1, &src, NULL); glCompileShader(s); glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    return ok ? s : 0;
}

static int gpu_open(dev_t dev) {
    int fd = -1;
    DIR *d = opendir("/dev/dri");
    for (struct dirent *e; d && fd < 0 && (e = readdir(d));) {
        char path[300]; struct stat st;
        snprintf(path, sizeof path, "/dev/dri/%s", e->d_name);
        if (!strncmp(e->d_name, "renderD", 7) && !stat(path, &st) && st.st_rdev == dev) fd = open(path, O_RDWR | O_CLOEXEC);
    }
    if (d) closedir(d);
    if (fd < 0 || !(gbm = gbm_create_device(fd))) return 0;
    PFNEGLGETPLATFORMDISPLAYEXTPROC get = (void *)eglGetProcAddress("eglGetPlatformDisplayEXT");
    if (!get || (egl = get(EGL_PLATFORM_GBM_KHR, gbm, NULL)) == EGL_NO_DISPLAY || !eglInitialize(egl, NULL, NULL)) return 0;
    const char *ext = eglQueryString(egl, EGL_EXTENSIONS);
    if (!ext || !strstr(ext, "EGL_EXT_image_dma_buf_import_modifiers") || !strstr(ext, "EGL_KHR_no_config_context")) return 0;
    eglBindAPI(EGL_OPENGL_ES_API);
    // usual priority: with a low one a busy browser keeps this tiny job waiting for most of a second
    static const EGLint want[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext c = eglCreateContext(egl, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, want);
    if (c == EGL_NO_CONTEXT || !eglMakeCurrent(egl, EGL_NO_SURFACE, EGL_NO_SURFACE, c)) return 0;
    make_image = (void *)eglGetProcAddress("eglCreateImageKHR");
    drop_image = (void *)eglGetProcAddress("eglDestroyImageKHR");
    image_to_texture = (void *)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    if (!make_image || !drop_image || !image_to_texture) return 0;
    // every output pixel is the mean of its N x N block: taps between four pixels let the card average those for free
    int taps = (N + 1) / 2;
    char src[1100];
    snprintf(src, sizeof src,
             "precision highp float; uniform sampler2D t; uniform vec2 px; void main() {"
             "vec2 o = floor(gl_FragCoord.xy) * %d.0; vec3 s = vec3(0.0);"
             "for (int i = 0; i < %d; i++) for (int j = 0; j < %d; j++) s += texture2D(t, (o + vec2(float(i), float(j)) * %f + %f) * px).rgb;"
             "gl_FragColor = vec4(s.bgr / %d.0, 1.0); }", N, taps, taps, (double)N / taps, (double)N / taps / 2, taps * taps);
    if (fit_w) snprintf(src, sizeof src, "%s",
             "precision highp float; uniform sampler2D t; uniform vec2 px, from, way, lim; uniform float k; void main() {"
             "vec2 q = gl_FragCoord.xy; float a = dot(q, way) * k; vec2 o = q * (1.0 - way) + from; float k1 = max(k, 1.0); float ik = 1.0 / k1; float r = 2.0 * k1;"
             "float i0 = max(floor(a - r), 0.0) + 0.5; float hi = min(a + r, lim.x); vec4 s = vec4(0.0); float n = 0.0;"
             "for (int i = 0; i < 66; i++) { float c = i0 + float(i); if (c >= hi) break; float d = abs(c - a) * ik; if (d < 2.0) {"
             "float x = 3.14159265 * max(d, 1e-4), g = sin(x) * sin(x * 0.5) / (x * x * 0.5);"
             "s += texture2D(t, (o + way * c) * px) * g; n += g; } }"
             "s = n > 0.0 ? clamp(s / n, 0.0, 1.0) : vec4(0.0); gl_FragColor = lim.y > 0.5 ? vec4(min(s.bgr, s.aaa), s.a) : s; }");
    GLuint v = shader(GL_VERTEX_SHADER, "attribute vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }"), f = shader(GL_FRAGMENT_SHADER, src);
    if (!v || !f) return 0;
    GLuint prog = glCreateProgram(); GLint ok = 0;
    glAttachShader(prog, v); glAttachShader(prog, f); glBindAttribLocation(prog, 0, "p"); glLinkProgram(prog);
    glGetProgramiv(prog, GL_LINK_STATUS, &ok);
    if (!ok) return 0;
    two = prog;
    glUseProgram(prog);
    u_px = glGetUniformLocation(prog, "px");
    if (fit_w) {
        u_from = glGetUniformLocation(prog, "from");
        u_way = glGetUniformLocation(prog, "way");
        u_lim = glGetUniformLocation(prog, "lim");
        u_k = glGetUniformLocation(prog, "k");
    }
    static const GLfloat tri[] = {-1, -1, 3, -1, -1, 3};
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, tri); glEnableVertexAttribArray(0);
    glPixelStorei(GL_PACK_ALIGNMENT, 1);
    return 1;
}

static void gpu_drop(struct win *w) {
    if (w->fbo) glDeleteFramebuffers(1, &w->fbo);
    if (w->small) glDeleteTextures(1, &w->small);
    if (w->tex) glDeleteTextures(1, &w->tex);
    if (w->image) drop_image(egl, w->image);
    if (w->bo) gbm_bo_destroy(w->bo);
    w->fbo = w->small = w->tex = 0; w->image = NULL; w->bo = NULL;
}

static GLuint texture(GLint filter) {
    GLuint t; glGenTextures(1, &t); glBindTexture(GL_TEXTURE_2D, t);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filter); glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filter);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE); glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    return t;
}

static int gpu_buffer(struct win *w) {
    if (!dmabuf || !w->nmods || !w->dev || getenv("LIVEWIN_SHM") || gpu < 0) return 0;
    if (!gpu) gpu = gpu_open(w->dev) ? 1 : -1;
    if (gpu < 0) return 0;
    w->bo = gbm_bo_create_with_modifiers2(gbm, w->w, w->h, FMT, w->mods, w->nmods, GBM_BO_USE_RENDERING);
    if (!w->bo) return 0;
    uint64_t mod = gbm_bo_get_modifier(w->bo);
    int planes = gbm_bo_get_plane_count(w->bo), fds[4] = {-1, -1, -1, -1}, good = planes > 0 && planes <= 4;
    static const EGLint names[4][5] = {
        {EGL_DMA_BUF_PLANE0_FD_EXT, EGL_DMA_BUF_PLANE0_OFFSET_EXT, EGL_DMA_BUF_PLANE0_PITCH_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE1_FD_EXT, EGL_DMA_BUF_PLANE1_OFFSET_EXT, EGL_DMA_BUF_PLANE1_PITCH_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE2_FD_EXT, EGL_DMA_BUF_PLANE2_OFFSET_EXT, EGL_DMA_BUF_PLANE2_PITCH_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE3_FD_EXT, EGL_DMA_BUF_PLANE3_OFFSET_EXT, EGL_DMA_BUF_PLANE3_PITCH_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_HI_EXT}};
    EGLint at[60] = {EGL_WIDTH, w->w, EGL_HEIGHT, w->h, EGL_LINUX_DRM_FOURCC_EXT, FMT}; int n = 6;
    for (int i = 0; good && i < planes; i++) {
        if ((fds[i] = gbm_bo_get_fd_for_plane(w->bo, i)) < 0) { good = 0; break; }
        EGLint v[5] = {fds[i], gbm_bo_get_offset(w->bo, i), gbm_bo_get_stride_for_plane(w->bo, i), (EGLint)(mod & 0xffffffff), (EGLint)(mod >> 32)};
        for (int k = 0; k < 5; k++) { at[n++] = names[i][k]; at[n++] = v[k]; }
    }
    at[n] = EGL_NONE;
    if (good) good = (w->image = make_image(egl, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, at)) != EGL_NO_IMAGE_KHR;
    if (good) {
        if (!fit_w) {
            w->small = texture(GL_NEAREST);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w->w / N, w->h / N, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
            glGenFramebuffers(1, &w->fbo); glBindFramebuffer(GL_FRAMEBUFFER, w->fbo);
            glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, w->small, 0);
        }
        w->tex = texture(GL_LINEAR);
        image_to_texture(GL_TEXTURE_2D, w->image);
        good = (fit_w || glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE) && glGetError() == GL_NO_ERROR;
    }
    if (good) {
        struct zwp_linux_buffer_params_v1 *p = zwp_linux_dmabuf_v1_create_params(dmabuf);
        for (int i = 0; i < planes; i++)
            zwp_linux_buffer_params_v1_add(p, fds[i], i, gbm_bo_get_offset(w->bo, i), gbm_bo_get_stride_for_plane(w->bo, i), mod >> 32, mod & 0xffffffff);
        w->buffer = zwp_linux_buffer_params_v1_create_immed(p, w->w, w->h, FMT, 0);
        zwp_linux_buffer_params_v1_destroy(p);
    } else gpu_drop(w);
    for (int i = 0; i < 4; i++) if (fds[i] >= 0) close(fds[i]);
    return good;
}

static int gpu_shrink(struct win *w, uint8_t *out, uint32_t W, uint32_t H) {
    static uint8_t rgba[SLOT / 3 * 4 + 16];
    glBindFramebuffer(GL_FRAMEBUFFER, w->fbo); glViewport(0, 0, W, H);
    glBindTexture(GL_TEXTURE_2D, w->tex);
    glUniform2f(u_px, 1.0f / w->w, 1.0f / w->h);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    if (glGetError() != GL_NO_ERROR) return 0;
    for (size_t i = 0, n = (size_t)W * H; i < n; i++) { out[i * 3] = rgba[i * 4]; out[i * 3 + 1] = rgba[i * 4 + 1]; out[i * 3 + 2] = rgba[i * 4 + 2]; }
    return 1;
}

// ---- LIVEWIN_FIT
// Where along a line of the picture the window itself begins: there it is the least transparent.
static uint32_t begin(const uint8_t *alpha, size_t step, uint32_t len, uint32_t size) {
    uint64_t sum = 0, best = 0; uint32_t a = 0, b = 0;
    for (uint32_t i = 0; i < size; i++) sum += alpha[i * step];
    best = sum;
    for (uint32_t i = 1; i + size <= len; i++) {
        sum += alpha[(i + size - 1) * step]; sum -= alpha[(i - 1) * step];
        if (sum > best) { best = sum; a = b = i; } else if (sum == best && b == i - 1) b = i;
    }
    return (a + b) / 2;
}
static void find(struct win *w, const uint8_t *row, const uint8_t *col, size_t rs, size_t cs) {
    if (!w->known) { w->mx = w->gw && w->gw < w->w ? w->w - w->gw : 0; w->my = w->gh && w->gh < w->h ? w->h - w->gh : 0; w->known = 1; }
    w->cw = w->w > w->mx + 8 ? w->w - w->mx : w->w; w->ch = w->h > w->my + 8 ? w->h - w->my : w->h;
    w->cx = begin(row, rs, w->w, w->cw); w->cy = begin(col, cs, w->h, w->ch);
    if (w->cw > 8 && w->ch > 8) { w->cx++; w->cy++; w->cw -= 2; w->ch -= 2; }      // the size may be rounded: no line of shadow at the edge
    w->found = 1;
}
static void fitted(struct win *w, uint32_t *W, uint32_t *H) {
    double k = (double)w->cw / fit_w, j = (double)w->ch / fit_h;
    if (j > k) k = j;
    if (k < 1) k = 1;
    *W = w->cw / k + .5; *H = w->ch / k + .5;
    *W = *W < 1 ? 1 : *W > fit_w ? fit_w : *W; *H = *H < 1 ? 1 : *H > fit_h ? fit_h : *H;
}
static void pass(GLuint tex, float tw, float th, float x, float y, int down, float k, float len, uint32_t W, uint32_t H) {
    glBindTexture(GL_TEXTURE_2D, tex); glViewport(0, 0, W, H);
    glUniform2f(u_px, 1 / tw, 1 / th); glUniform2f(u_from, x, y);
    glUniform2f(u_way, !down, down); glUniform1f(u_k, k);
    glUniform2f(u_lim, len, down); glDrawArrays(GL_TRIANGLES, 0, 3);
}
static int gpu_fit(struct win *w, uint8_t *out, uint32_t *W, uint32_t *H) {
    static GLuint fbo, end, mid_fbo, mid;
    static uint32_t mid_h;
    if (!fbo) {
        end = texture(GL_NEAREST); glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, fit_w, fit_h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
        glGenFramebuffers(1, &fbo);
        glGenFramebuffers(1, &mid_fbo);
    }
    if (!w->found) {
        uint8_t *row = malloc(w->w * 4), *col = malloc(w->h * 4);
        glBindFramebuffer(GL_FRAMEBUFFER, fbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, w->tex, 0);
        glReadPixels(0, w->h / 2, w->w, 1, GL_RGBA, GL_UNSIGNED_BYTE, row); glReadPixels(w->w / 2, 0, 1, w->h, GL_RGBA, GL_UNSIGNED_BYTE, col);
        int ok = glGetError() == GL_NO_ERROR;
        if (ok) find(w, row + 3, col + 3, 4, 4);
        free(row); free(col);
        if (!ok) return 0;
    }
    if (w->ch > mid_h) {
        if (mid) glDeleteTextures(1, &mid);
        mid = texture(GL_NEAREST);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, fit_w, w->ch, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
        glBindFramebuffer(GL_FRAMEBUFFER, mid_fbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, mid, 0);
        if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE || glGetError() != GL_NO_ERROR) {
            glDeleteTextures(1, &mid); mid = 0; mid_h = 0; return 0;
        }
        mid_h = w->ch;
    }
    fitted(w, W, H);
    glBindFramebuffer(GL_FRAMEBUFFER, mid_fbo);
    pass(w->tex, w->w, w->h, w->cx, w->cy, 0, (float)w->cw / *W, w->cw, *W, w->ch);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, end, 0);
    pass(mid, fit_w, mid_h, 0, 0, 1, (float)w->ch / *H, w->ch, *W, *H);
    glReadPixels(0, 0, *W, *H, GL_RGBA, GL_UNSIGNED_BYTE, out);
    return glGetError() == GL_NO_ERROR;
}
static void fit(struct win *w) {
    static uint8_t *ready;
    uint32_t W, H, *head = (uint32_t *)w->slot;
    if (!ready && !(ready = malloc(slot_len))) return;
    if (w->dma) { if (!gpu_fit(w, ready, &W, &H)) return; } else {      // without the card: the mean of what lies under every pixel
        if (!w->found) find(w, w->px + (size_t)(w->h / 2) * w->w * 4 + 3, w->px + (size_t)(w->w / 2) * 4 + 3, 4, (size_t)w->w * 4);
        fitted(w, &W, &H);
        for (uint32_t y = 0; y < H; y++) for (uint32_t x = 0; x < W; x++) {
            uint32_t x0 = (uint64_t)x * w->cw / W, x1 = (uint64_t)(x + 1) * w->cw / W, y0 = (uint64_t)y * w->ch / H, y1 = (uint64_t)(y + 1) * w->ch / H, s[4] = {0}, n = 0;
            for (uint32_t j = y0; j < y1 || j == y0; j++) for (uint32_t i = x0; i < x1 || i == x0; i++, n++)
                for (int c = 0; c < 4; c++) s[c] += w->px[((size_t)(w->cy + j) * w->w + w->cx + i) * 4 + c];
            for (int c = 0; c < 4; c++) ready[((size_t)y * W + x) * 4 + c] = s[c] / n;
        }
    }
    __atomic_store_n(&head[0], head[0] + 1, __ATOMIC_SEQ_CST);
    head[1] = W; head[2] = H; head[3] = (uint32_t)(now() * 1000);
    memcpy(w->slot + 16, ready, (size_t)W * H * 4);
    __atomic_store_n(&head[0], head[0] + 1, __ATOMIC_SEQ_CST);
}

// ---- frames
static void shrink(struct win *w) {
    if (fit_w) { fit(w); return; }
    uint32_t W = w->w / N, H = w->h / N;
    if (!W || !H || 16 + (size_t)W * H * 3 > SLOT) return;
    uint32_t *head = (uint32_t *)w->slot;
    static uint8_t ready[SLOT];                         // made here first, so that readers are locked out only for the copy
    if (w->dma) { if (!gpu_shrink(w, ready, W, H)) return; } else {
    uint8_t *out = ready;
    for (uint32_t y = 0; y < H; y++) {
        const uint8_t *row[16];
        for (int k = 0; k < N; k++) row[k] = w->px + (size_t)(y * N + k) * w->w * 4;
        for (uint32_t x = 0; x < W; x++, out += 3) {
            unsigned b = 0, g = 0, r = 0;
            for (int k = 0; k < N; k++) { const uint8_t *p = row[k] + (size_t)(x * N + k) * 4; b += p[0]; g += p[1]; r += p[2]; }
            out[0] = b / N; out[1] = g / N; out[2] = r / N;
        }
    } }
    __atomic_store_n(&head[0], head[0] + 1, __ATOMIC_SEQ_CST);
    head[1] = W; head[2] = H; head[3] = (uint32_t)(now() * 1000);
    memcpy(w->slot + 16, ready, (size_t)W * H * 3);
    __atomic_store_n(&head[0], head[0] + 1, __ATOMIC_SEQ_CST);
}
static void f_transform(void *d, struct ext_image_copy_capture_frame_v1 *f, uint32_t t) {}
static void f_damage(void *d, struct ext_image_copy_capture_frame_v1 *f, int32_t x, int32_t y, int32_t w, int32_t h) {}
static void f_time(void *d, struct ext_image_copy_capture_frame_v1 *f, uint32_t a, uint32_t b, uint32_t c) {}
static void f_end(struct win *w, struct ext_image_copy_capture_frame_v1 *f) {
    ext_image_copy_capture_frame_v1_destroy(f); w->frame = NULL; w->busy = 0;
}
static void make_buffer(struct win *v, int card);
static void f_ready(void *d, struct ext_image_copy_capture_frame_v1 *f) {
    struct win *w = d;
    double t = now();
    shrink(w); f_end(w, f);
    // How long the card took for this tiny job tells how much room it has. A free one needs about a millisecond and gets no
    // pause at all: every pause is time by which the glass lags behind. One that is busy or slowed down (power limit) takes
    // ten, and then every picture costs the desktop frames: leave it longer pauses.
    if (fit_w && !w->dma) w->seen = 1;
    if (fit_w && w->seen) {
        double e = now();
        if (e + 0.035 > next_live) next_live = e + 0.035;
    }
    if (w->dma && w->seen++) {
        double e = now(), c = e - t;
        w->cost += (c - w->cost) * (w->cost ? .2 : 1);
        double pause = (w->cost - .0025) * 14;
        double rest = e + (pause < 0 ? 0 : pause < .15 ? pause : .15);
        if (rest > w->next) w->next = rest;
    }
    if (!w->dma && !w->tried) { w->tried = 1; make_buffer(w, 1); }
}
static void f_failed(void *d, struct ext_image_copy_capture_frame_v1 *f, uint32_t why) {
    struct win *w = d;
    f_end(w, f);
    if (why == EXT_IMAGE_COPY_CAPTURE_FRAME_V1_FAILURE_REASON_STOPPED) w->dead = 1;
    w->next = now() + .1;
}
static const struct ext_image_copy_capture_frame_v1_listener f_l = {f_transform, f_damage, f_time, f_ready, f_failed};

static void s_size(void *d, struct ext_image_copy_capture_session_v1 *s, uint32_t w, uint32_t h) { struct win *v = d; v->nw = w; v->nh = h; }
static void s_shm(void *d, struct ext_image_copy_capture_session_v1 *s, uint32_t f) {
    struct win *v = d;
    uint32_t best = fit_w ? WL_SHM_FORMAT_ARGB8888 : WL_SHM_FORMAT_XRGB8888;
    if (f == best || ((f == WL_SHM_FORMAT_ARGB8888 || f == WL_SHM_FORMAT_XRGB8888) && !v->has_fmt)) { v->fmt = f; v->has_fmt = 1; }
}
static void s_dev(void *d, struct ext_image_copy_capture_session_v1 *s, struct wl_array *a) {
    if (a->size == sizeof(dev_t)) memcpy(&((struct win *)d)->dev, a->data, sizeof(dev_t));
}
static void s_dma(void *d, struct ext_image_copy_capture_session_v1 *s, uint32_t f, struct wl_array *a) {
    struct win *v = d;
    if (f != FMT) return;
    v->nmods = 0;
    for (size_t i = 0; i < a->size / 8 && v->nmods < 128; i++) memcpy(&v->mods[v->nmods++], (char *)a->data + i * 8, 8);
}
// Getting the graphics card ready takes a tenth of a second, which an opening island would have to wait for: the first
// picture comes through shared memory, all others over the card.
static void make_buffer(struct win *v, int card) {
    if (v->buffer) { wl_buffer_destroy(v->buffer); if (v->dma) gpu_drop(v); else munmap(v->px, v->len); v->buffer = NULL; }
    v->len = (size_t)v->w * v->h * 4;
    v->ready = v->dma = v->w >= (uint32_t)N && v->h >= (uint32_t)N && card && gpu_buffer(v);
    if (v->dma) return;
    if (!v->has_fmt) { v->dead = 1; return; }
    int fd = memfd_create("livewin", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, v->len) < 0) { v->dead = 1; return; }
    v->px = mmap(NULL, v->len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    struct wl_shm_pool *p = wl_shm_create_pool(shm, fd, v->len);
    v->buffer = wl_shm_pool_create_buffer(p, 0, v->w, v->h, v->w * 4, v->fmt);
    wl_shm_pool_destroy(p); close(fd);
    v->ready = v->px != MAP_FAILED;
}
static void s_done(void *d, struct ext_image_copy_capture_session_v1 *s) {
    struct win *v = d;
    if (!v->nw || !v->nh) { v->dead = 1; return; }
    if (v->buffer && v->nw == v->w && v->nh == v->h) return;
    v->w = v->nw; v->h = v->nh; v->found = 0;
    make_buffer(v, v->tried);
}
static void s_stop(void *d, struct ext_image_copy_capture_session_v1 *s) { ((struct win *)d)->dead = 1; }
static const struct ext_image_copy_capture_session_v1_listener s_l = {s_size, s_shm, s_dev, s_dma, s_done, s_stop};

// ---- globals
static void g_add(void *d, struct wl_registry *r, uint32_t n, const char *i, uint32_t v) {
    if (!strcmp(i, wl_shm_interface.name)) shm = wl_registry_bind(r, n, &wl_shm_interface, 1);
    else if (!strcmp(i, zwp_linux_dmabuf_v1_interface.name) && v >= 3) dmabuf = wl_registry_bind(r, n, &zwp_linux_dmabuf_v1_interface, 3);
    else if (!strcmp(i, wl_output_interface.name) && v >= 4) {
        struct screen *n_ = calloc(1, sizeof *n_);
        n_->o = wl_registry_bind(r, n, &wl_output_interface, 4); n_->next = screens; screens = n_;
        wl_output_add_listener(n_->o, &o_l, n_);
    } else if (!strcmp(i, ext_output_image_capture_source_manager_v1_interface.name))
        osources = wl_registry_bind(r, n, &ext_output_image_capture_source_manager_v1_interface, 1);
    else if (!strcmp(i, ext_foreign_toplevel_list_v1_interface.name)) {
        list = wl_registry_bind(r, n, &ext_foreign_toplevel_list_v1_interface, 1);
        ext_foreign_toplevel_list_v1_add_listener(list, &l_l, NULL);
    } else if (!strcmp(i, ext_foreign_toplevel_image_capture_source_manager_v1_interface.name))
        sources = wl_registry_bind(r, n, &ext_foreign_toplevel_image_capture_source_manager_v1_interface, 1);
    else if (!strcmp(i, ext_image_copy_capture_manager_v1_interface.name))
        copy = wl_registry_bind(r, n, &ext_image_copy_capture_manager_v1_interface, 1);
}
static void g_del(void *d, struct wl_registry *r, uint32_t n) {}
static const struct wl_registry_listener g_l = {g_add, g_del};

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "list")) N = -1;
    else if (argc < 5) { fprintf(stderr, "usage: livewin FILE N FPS IDENTIFIER...\n"); return 2; }
    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) return 3;
    struct wl_registry *reg = wl_display_get_registry(dpy);
    wl_registry_add_listener(reg, &g_l, NULL);
    wl_display_roundtrip(dpy); wl_display_roundtrip(dpy); wl_display_roundtrip(dpy);
    if (!shm || !list || !sources || !copy) { fprintf(stderr, "the compositor cannot capture windows\n"); return 4; }
    if (N < 0) { for (struct handle *h = handles; h; h = h->next) puts(h->id); return 0; }
    N = atoi(argv[2]); gap = 1.0 / atof(argv[3]);
    if (N < 1 || N > 16) return 2;
    count = argc - 4 > MAXW ? MAXW : argc - 4;
    const char *f_ = getenv("LIVEWIN_FIT");
    if (f_ && (sscanf(f_, "%ux%u", &fit_w, &fit_h) != 2 || fit_w < 16 || fit_h < 16 || fit_w > 8192 || fit_h > 8192)) return 2;
    if (fit_w) slot_len = ((size_t)fit_w * fit_h * 4 + 16 + 4095) & ~(size_t)4095;
    int fd = open(argv[1], O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0 || ftruncate(fd, (off_t)slot_len * count) < 0) return 5;
    uint8_t *mem = mmap(NULL, (size_t)slot_len * count, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (mem == MAP_FAILED) return 5;
    for (int i = 0; i < count; i++) {
        struct win *w = &wins[i];
        w->want = argv[4 + i];
        char *more = fit_w ? strchr(argv[4 + i], ':') : NULL;
        if (more) { *more = 0; sscanf(more + 1, "%ux%u", &w->gw, &w->gh); }
        w->slot = mem + slot_len * i; w->dead = 1; w->tried = getenv("LIVEWIN_CARD") != NULL;
        if (!strncmp(w->want, "output:", 7) && osources)
            for (struct screen *o = screens; o; o = o->next) if (!strcmp(o->name, w->want + 7)) {
                w->dead = 0;
                struct ext_image_capture_source_v1 *src = ext_output_image_capture_source_manager_v1_create_source(osources, o->o);
                w->session = ext_image_copy_capture_manager_v1_create_session(copy, src, 0);
                ext_image_copy_capture_session_v1_add_listener(w->session, &s_l, w);
                ext_image_capture_source_v1_destroy(src);
            }
        for (struct handle *h = handles; h; h = h->next) if (!strcmp(h->id, w->want)) {
            w->handle = h->h; w->dead = 0;
            struct ext_image_capture_source_v1 *src = ext_foreign_toplevel_image_capture_source_manager_v1_create_source(sources, h->h);
            w->session = ext_image_copy_capture_manager_v1_create_session(copy, src, 0);
            ext_image_copy_capture_session_v1_add_listener(w->session, &s_l, w);
            ext_image_capture_source_v1_destroy(src);
        }
    }
    struct pollfd p[2] = {{wl_display_get_fd(dpy), POLLIN, 0}, {0, POLLIN, 0}};
    for (;;) {
        double t = now(), wait = 1.0;
        int under = 0, need_first = 0;
        if (fit_w) for (int i = 0; i < count; i++) {
            under += wins[i].busy && !wins[i].seen;               // first frames one by one so the desktop stays smooth
            need_first += !wins[i].dead && wins[i].ready && !wins[i].seen;
        }
        for (int i = 0; i < count; i++) {
            struct win *w = &wins[i];
            if (fit_w && ((under && !w->seen) || (need_first && w->seen))) continue;
            if (w->dead || !w->ready || w->busy) continue;
            double due = (fit_w && w->seen && next_live > w->next) ? next_live : w->next;
            if (t < due) { if (due - t < wait) wait = due - t; continue; }
            w->frame = ext_image_copy_capture_session_v1_create_frame(w->session);
            ext_image_copy_capture_frame_v1_add_listener(w->frame, &f_l, w);
            ext_image_copy_capture_frame_v1_attach_buffer(w->frame, w->buffer);
            ext_image_copy_capture_frame_v1_damage_buffer(w->frame, 0, 0, w->w, w->h);
            ext_image_copy_capture_frame_v1_capture(w->frame);
            w->busy = 1; w->next = t + gap; under += fit_w && !w->seen;
        }
        while (wl_display_prepare_read(dpy) != 0) wl_display_dispatch_pending(dpy);
        if (wl_display_flush(dpy) < 0 && errno != EAGAIN) return 6;
        if (poll(p, 2, (int)(wait * 1000) + 1) < 0 && errno != EINTR) return 6;
        if (p[1].revents) { wl_display_cancel_read(dpy); unlink(argv[1]); return 0; }
        if (p[0].revents & POLLIN) { if (wl_display_read_events(dpy) < 0) return 6; }
        else { wl_display_cancel_read(dpy); if (p[0].revents) return 6; }
        if (wl_display_dispatch_pending(dpy) < 0) return 6;
    }
}
