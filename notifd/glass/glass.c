// The pixel work of the liquid glass, for gfx.py (which has the same in numpy, about ten times slower, as a fallback).
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))

// 5-wide box blur, down the columns and then along the rows; n values per row, c apart
static void down(const uint16_t *restrict a, uint16_t *restrict o, int h, int n) {
    for (int y = 0; y < h; y++) {
        const uint16_t *r[5];
        for (int k = 0; k < 5; k++) r[k] = a + (size_t)MIN(MAX(y + k - 2, 0), h - 1) * n;
        const uint16_t *restrict p = r[0], *restrict q = r[1], *restrict s = r[2], *restrict t = r[3], *restrict u = r[4];
        uint16_t *restrict d = o + (size_t)y * n;
        for (int x = 0; x < n; x++) d[x] = (uint16_t)((uint16_t)(p[x] + q[x] + s[x] + t[x] + u[x]) * 51 + 128) >> 8;
    }
}
static void along(const uint16_t *restrict a, uint16_t *restrict o, int h, int w) {
    int n = w * 3;
    uint16_t *e = malloc((n + 12) * sizeof *e);
    if (!e) return;
    for (int y = 0; y < h; y++) {
        const uint16_t *s = a + (size_t)y * n;
        memcpy(e + 6, s, n * sizeof *e);
        for (int c = 0; c < 3; c++) { e[c] = e[3 + c] = s[c]; e[n + 6 + c] = e[n + 9 + c] = s[n - 3 + c]; }
        uint16_t *restrict d = o + (size_t)y * n;
        for (int x = 0; x < n; x++) d[x] = (uint16_t)((uint16_t)(e[x] + e[x + 3] + e[x + 6] + e[x + 9] + e[x + 12]) * 51 + 128) >> 8;
    }
    free(e);
}

// h x w x 3 in, 2h x 2w x 3 out: blurred, a little more colourful, twice as large
int soften(const uint8_t *in, int h, int w, uint8_t *out) {
    size_t n = (size_t)h * w * 3;
    uint16_t *a = malloc(n * 5 * sizeof *a), *b = malloc(n * 4 * sizeof *b);
    if (!a || !b) { free(a); free(b); return 0; }
    for (size_t i = 0; i < n; i++) a[i] = in[i];
    down(a, b, h, w * 3); along(b, a, h, w);
    for (size_t i = 0; i < n; i += 3) {
        float g = (a[i] + a[i + 1] + a[i + 2]) / 3.0f;
        for (int c = 0; c < 3; c++) { float v = g + (a[i + c] - g) * 1.18f; b[i + c] = (uint16_t)(v < 0 ? 0 : v > 255 ? 255 : v); }
    }
    for (int y = 0; y < h; y++) {
        uint16_t *d = a + (size_t)y * 2 * w * 6; const uint16_t *s = b + (size_t)y * w * 3;
        for (int x = 0; x < w; x++, s += 3, d += 6) { d[0] = d[3] = s[0]; d[1] = d[4] = s[1]; d[2] = d[5] = s[2]; }
        memcpy(a + ((size_t)y * 2 + 1) * w * 6, a + (size_t)y * 2 * w * 6, (size_t)w * 6 * sizeof *a);
    }
    down(a, b, h * 2, w * 6); along(b, a, h * 2, w * 2);
    for (size_t i = 0; i < n * 4; i++) out[i] = (uint8_t)a[i];
    free(a); free(b);
    return 1;
}

// rows t..b and columns l..r of an image w wide, through a table, into three planes W wide at (y0, x0)
void plant(const uint8_t *img, int w, const uint8_t *lut, int t, int b, int l, int r, uint8_t *p0, uint8_t *p1, uint8_t *p2, int W, int y0, int x0) {
    for (int y = t; y < b; y++) {
        const uint8_t *s = img + ((size_t)y * w + l) * 3;
        size_t o = (size_t)(y0 + y) * W + x0 + l;
        for (int x = 0; x < r - l; x++, s += 3) { p0[o + x] = lut[s[0]]; p1[o + x] = lut[s[1]]; p2[o + x] = lut[s[2]]; }
    }
}

// The refracted, flowing picture. px/py: position of each column/row on the screen, bx/by: how far it is bent outwards;
// u, v, g (rows gh, columns gw): the flow and the light on it (-1..1, already scaled), stretched over the picture.
// Returns the mean brightness, 0..1, of the picture without the light.
float lens(const uint8_t *restrict p0, const uint8_t *restrict p1, const uint8_t *restrict p2, int W, int H, float fx, float fy,
           const float *restrict px, const float *restrict bx, const float *restrict py, const float *restrict by, int nw, int nh,
           const float *restrict u, const float *restrict v, const float *restrict g, int gw, int gh, uint8_t *restrict out, int stride) {
    float *m = malloc(sizeof(float) * ((size_t)gw * 3 + (size_t)nw * 4));
    int32_t *at = malloc(sizeof(int32_t) * (size_t)nw * 4);
    double sum = 0; long cnt = 0;
    if (!m || !at) { free(m); free(at); return .3f; }
    float *cu = m, *cv = m + gw, *cg = m + 2 * gw, *f = m + 3 * gw, *U = f + nw, *V = U + nw, *G = V + nw;
    int32_t *cell = at + 3 * nw;
    for (int x = 0; x < nw; x++) { float p = x * (gw - 1.0f) / MAX(nw - 1, 1); int i = MIN((int)p, gw - 2); cell[x] = i; f[x] = p - i; }
    static const float bend[3] = {.93f, 1.0f, 1.07f};       // red and blue bend a little differently
    const uint8_t *planes[3] = {p0, p1, p2};
    for (int y = 0; y < nh; y++) {
        float p = y * (gh - 1.0f) / MAX(nh - 1, 1); int i = MIN((int)p, gh - 2); float k = p - i;
        for (int x = 0; x < gw; x++) {
            size_t a = (size_t)i * gw + x, b = a + gw;
            cu[x] = u[a] + (u[b] - u[a]) * k; cv[x] = v[a] + (v[b] - v[a]) * k; cg[x] = g[a] + (g[b] - g[a]) * k;
        }
        for (int x = 0; x < nw; x++) { int c = cell[x]; float t = f[x]; U[x] = cu[c] + (cu[c + 1] - cu[c]) * t; V[x] = cv[c] + (cv[c + 1] - cv[c]) * t; G[x] = cg[c] + (cg[c + 1] - cg[c]) * t; }
        for (int c = 0; c < 3; c++) {
            float e = bend[c], row = py[y] + by[y] * e; int32_t *restrict o = at + c * nw;
            for (int x = 0; x < nw; x++) {
                float sx = (px[x] + (bx[x] + U[x]) * e) * fx, sy = (row + V[x] * e) * fy;
                sx = sx < 0 ? 0 : sx > W - 1 ? W - 1 : sx; sy = sy < 0 ? 0 : sy > H - 1 ? H - 1 : sy;
                o[x] = (int32_t)sy * W + (int32_t)sx;
            }
        }
        uint8_t *restrict d = out + (size_t)y * stride;
        if (!(y & 7)) for (int x = 0; x < nw; x += 8, cnt++) sum += .3 * p0[at[x]] + .59 * p1[at[nw + x]] + .11 * p2[at[2 * nw + x]];
        for (int x = 0; x < nw; x++) {
            float t = G[x], a = 1 - fabsf(t), w = t > 0 ? t * 255 + .5f : .5f;
            d[x * 4 + 2] = (uint8_t)(planes[0][at[x]] * a + w);
            d[x * 4 + 1] = (uint8_t)(planes[1][at[nw + x]] * a + w);
            d[x * 4] = (uint8_t)(planes[2][at[2 * nw + x]] * a + w);
            d[x * 4 + 3] = 255;
        }
    }
    free(m); free(at);
    return cnt ? (float)(sum / cnt / 255) : .3f;
}

// lay a colour of strength a over the whole picture (BGRx)
void tint(uint8_t *px, int stride, int w, int h, float r, float g, float b, float a) {
    uint8_t t[3][256]; float c[3] = {b, g, r};
    for (int k = 0; k < 3; k++) for (int i = 0; i < 256; i++) t[k][i] = (uint8_t)(i * (1 - a) + c[k] * 255 * a + .5f);
    for (int y = 0; y < h; y++) { uint8_t *d = px + (size_t)y * stride; for (int x = 0; x < w; x++, d += 4) { d[0] = t[0][d[0]]; d[1] = t[1][d[1]]; d[2] = t[2][d[2]]; } }
}
